"""Python block implementations. Images stay in Python; flows pass image IDs."""
from collections import OrderedDict
from pathlib import Path
from threading import RLock, Event
from uuid import uuid4
import json
import math
import subprocess
import sys
import tempfile
import os
import signal
from .camera import tagged_image_array, intensity_image
from .tiff_metadata import save_tiff, json_value, utc_now
from .acquisition import Acquisitions
from .calibration import frame_calibration
import numpy as np
from scipy import ndimage
import tifffile


class Engine:
    def __init__(self, output_dir, max_images=32):
        self.output_dir = Path(output_dir).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.images = OrderedDict()
        self.max_images = max_images
        self.core = None
        self.lock = RLock()
        self.image_lock = RLock()
        self.preview = None
        self.acquisitions = Acquisitions(self)
        self.closed = Event()
        self.script_lock = RLock()
        self.script_processes = set()

    def store(self, image, metadata=None):
        image = np.asarray(image)
        if image.size == 0 or not (image.ndim in (2, 5) or (image.ndim == 3 and image.shape[2] == 3)):
            raise ValueError("Expected a nonempty grayscale, RGB, or XYCZT image")
        with self.image_lock:
            key = uuid4().hex
            self.images[key] = (image, dict(metadata or {}))
            while len(self.images) > self.max_images:
                self.images.popitem(last=False)
            self.preview = (key, image, dict(metadata or {}))
        return {"image_id": key, "shape": list(image.shape), "dtype": str(image.dtype),
                "metadata": dict(metadata or {})}

    @staticmethod
    def number(value, name, lower=-float('inf'), upper=float('inf')):
        value = float(value)
        if not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError(f'{name} must be finite and between {lower} and {upper}')
        return value

    def get_core(self):
        if self.core is None:
            from pycromanager import Core
            self.core = Core()
        return self.core

    def preview_snapshot(self):
        with self.image_lock:
            return self.preview

    def execute(self, operation, params, payload):
        if not isinstance(params, dict):
            raise ValueError('Parameters must be a JSON object')
        if operation == 'series_next':
            return self.acquisitions.next(params['job_id'])
        if operation == 'stop':
            return self.acquisitions.stop(params.get('job_id'))
        if self.closed.is_set():
            raise ValueError('Application is shutting down')
        if operation == 'script':
            return self.run_script(params, payload)
        with self.lock:
            if operation == 'series_start':
                return self.acquisitions.start(params)
            if operation in ('snap', 'stage', 'autofocus') and self.acquisitions.status()['status'] != 'idle':
                raise ValueError('Camera/stage is reserved by an acquisition. Stop it first.')
            return self._execute(operation, params, payload)

    @staticmethod
    def kill_script(process):
        try:
            if os.name == 'posix':
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            pass

    def close(self):
        self.closed.set()
        self.acquisitions.stop()
        with self.script_lock:
            for process in self.script_processes:
                self.kill_script(process)

    def stage(self, params, payload):
        action = params.get('action', 'read')
        mode = params.get('mode', 'absolute')
        if action not in ('read', 'move') or mode not in ('absolute', 'relative'):
            raise ValueError('Use action read/move and mode absolute/relative')
        # Validate every requested coordinate before any hardware calls.
        requested = {axis: self.number(params[axis], axis) for axis in ('x', 'y', 'z') if axis in params}
        core = self.get_core()
        xy, focus = core.get_xy_stage_device(), core.get_focus_device()
        position = {}
        if xy:
            position.update(x=core.get_x_position(), y=core.get_y_position())
        if focus:
            position['z'] = core.get_position()
        if action == 'move':
            if not requested:
                raise ValueError('Specify at least one of x, y, z in micrometers')
            if any(axis not in position for axis in requested):
                raise ValueError('Requested stage is not configured in Micro-Manager')
            target = {axis: value + (position[axis] if mode == 'relative' else 0)
                      for axis, value in requested.items()}
            for axis, value in target.items():
                limits = params.get('limits', {}).get(axis)
                if limits is not None:
                    low, high = (self.number(v, 'Stage limit') for v in limits)
                    if low > high or not low <= value <= high:
                        raise ValueError(f'{axis} target is outside configured limits')
            if 'x' in target or 'y' in target:
                core.set_xy_position(target.get('x', position['x']), target.get('y', position['y']))
                core.wait_for_device(xy)
            if 'z' in target:
                core.set_position(target['z'])
                core.wait_for_device(focus)
            if xy:
                position.update(x=core.get_x_position(), y=core.get_y_position())
            if focus:
                position['z'] = core.get_position()
        return {**(payload if isinstance(payload, dict) else {}),
                'stage': {axis+'_um': float(value) for axis, value in position.items()}}

    def autofocus(self, params, payload):
        method = params.get('method', 'device')
        if method not in ('device', 'image'):
            raise ValueError('Autofocus method must be device or image')
        core = self.get_core()
        focus = core.get_focus_device()
        if not focus:
            raise ValueError('No focus stage configured in Micro-Manager')
        if method == 'device':
            device = core.get_auto_focus_device()
            if not device:
                raise ValueError('No autofocus device configured. Configure one or use method image.')
            core.full_focus()
            core.wait_for_device(focus)
            result = {'method': method, 'device': device, 'z_um': float(core.get_position())}
        else:
            span = self.number(params.get('range_um', 10), 'Focus range', .001, 1000)
            step = self.number(params.get('step_um', 1), 'Focus step', .001, span)
            exposure = self.number(params.get('exposure', 50), 'Exposure', .001, 60000)
            count = int(math.ceil(span / step)) + 1
            if count > 101:
                raise ValueError('Autofocus scan is limited to 101 positions')
            original = float(core.get_position())
            positions = np.linspace(original-span/2, original+span/2, count)
            low = self.number(params.get('z_min', positions[0]), 'z_min')
            high = self.number(params.get('z_max', positions[-1]), 'z_max')
            if low > positions[0] or high < positions[-1]:
                raise ValueError('Autofocus scan exceeds Z limits')
            scores = []
            try:
                for z in positions:
                    core.set_position(float(z))
                    core.wait_for_device(focus)
                    frame = self._execute('snap', {'exposure': exposure}, None)
                    image = self.images[frame['image_id']][0]
                    scores.append(float(ndimage.laplace(intensity_image(image).astype(np.float32)).var()))
                best = int(np.argmax(scores))
                core.set_position(float(positions[best]))
                core.wait_for_device(focus)
                # Refresh the preview at the selected plane.
                self._execute('snap', {'exposure': exposure}, None)
            except Exception:
                core.set_position(original)
                core.wait_for_device(focus)
                raise
            result = {'method': method, 'z_um': float(positions[best]), 'score': scores[best],
                      'positions_um': positions.tolist(), 'scores': scores}
        return {**(payload if isinstance(payload, dict) else {}), 'autofocus': result}

    def run_script(self, params, payload):
        timeout = self.number(params.get('timeout', 60), 'Script timeout', .1, 3600)
        code = params.get('code', '')
        if not isinstance(code, str) or not code.strip():
            raise ValueError('Enter Python code in the script node')
        image, metadata = None, {}
        if isinstance(payload, dict) and 'image_id' in payload:
            with self.image_lock:
                if payload['image_id'] not in self.images:
                    raise ValueError('Image reference expired')
                image, metadata = self.images[payload['image_id']]
        with tempfile.TemporaryDirectory(prefix='enderblocks-script-') as folder:
            folder = Path(folder)
            if image is not None:
                np.save(folder / 'input.npy', image, allow_pickle=False)
            (folder / 'request.json').write_text(json.dumps({'code': code, 'payload': payload,
                'metadata': metadata, 'params': {k:v for k,v in params.items() if k != 'code'}}))
            with (folder / 'log.txt').open('wb') as log:
                with self.script_lock:
                    if self.closed.is_set():
                        raise ValueError('Application is shutting down')
                    process = subprocess.Popen([sys.executable, '-m', 'enderblocks.script_worker', str(folder)],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=os.name == 'posix')
                    self.script_processes.add(process)
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired as exc:
                    self.kill_script(process)
                    process.wait()
                    raise ValueError(f'Python script exceeded {timeout:g} seconds') from exc
                finally:
                    with self.script_lock:
                        self.script_processes.discard(process)
            with (folder / 'log.txt').open('rb') as log:
                log.seek(max(0, (folder / 'log.txt').stat().st_size-8192))
                output = log.read().decode(errors='replace')
            if process.returncode:
                raise ValueError('Python script failed:\n'+output)
            response = json.loads((folder / 'response.json').read_text())
            result = dict(payload) if isinstance(payload, dict) else {}
            if (folder / 'output.npy').exists():
                result.pop('saved_path', None)
                result.update(self.store(np.load(folder / 'output.npy', allow_pickle=False), response['metadata']))
            result.update(result=response['result'], script_stdout=output)
            return result

    def _execute(self, operation, params, payload):
        if operation == 'stage':
            return self.stage(params, payload)
        if operation == 'autofocus':
            return self.autofocus(params, payload)
        if operation == "simulate":
            acquired_at = utc_now()
            rng = np.random.default_rng()
            yy, xx = np.mgrid[:512, :512]
            image = rng.normal(100, 8, (512, 512))
            for _ in range(30):
                x, y = rng.uniform(20, 492, 2)
                image += rng.uniform(400, 2000) * np.exp(-((xx-x)**2+(yy-y)**2)/80)
            return self.store(np.clip(image, 0, 65535).astype(np.uint16), {"source": "simulation", "exposure_ms": float(params.get("exposure", 50)),
                "acquired_at_utc": acquired_at.isoformat().replace("+00:00", "Z"),
                "timestamp_unix_s": acquired_at.timestamp()})
        if operation == "snap":
            self.get_core()
            use_current = params.get("use_current_exposure", False)
            exposure = float(self.core.get_exposure() if use_current else params.get("exposure", 50))
            if not 0 < exposure <= 60000:
                raise ValueError("Exposure must be between 0 and 60000 ms")
            if not use_current:
                self.core.set_exposure(exposure)
            # Also wait for moves initiated outside Blocks4Mic. Device timeouts
            # must propagate before starting an exposure.
            for device in (self.core.get_xy_stage_device(), self.core.get_focus_device()):
                if device:
                    self.core.wait_for_device(device)
            acquired_at = utc_now()
            self.core.snap_image()
            tagged = self.core.get_tagged_image()
            image = tagged_image_array(tagged)
            metadata = {"source": "Micro-Manager", "exposure_ms": exposure,
                        "camera_pixel_type": str(tagged.tags.get("PixelType", "unknown")),
                        "color_space": "RGB" if image.ndim == 3 else "gray",
                        "acquired_at_utc": acquired_at.isoformat().replace("+00:00", "Z"),
                        "timestamp_unix_s": acquired_at.timestamp(),
                        "micro_manager_tags": json_value(tagged.tags)}
            if hasattr(self.core, 'get_xy_stage_device') and self.core.get_xy_stage_device():
                metadata['stage'] = dict(x_um=float(self.core.get_x_position()),
                                         y_um=float(self.core.get_y_position()))
            metadata.update(frame_calibration(self.core, image.shape))
            return self.store(image, metadata)
        with self.image_lock:
            if not isinstance(payload, dict) or payload.get("image_id") not in self.images:
                raise ValueError("Image is missing or expired. Run the acquisition node again.")
            image, metadata = self.images[payload["image_id"]]
        if operation == 'preview':
            with self.image_lock:
                self.preview = (payload['image_id'], image, metadata)
            return payload
        if operation == "gaussian":
            sigma = float(params.get("sigma", 1.5))
            if not 0 <= sigma <= 100:
                raise ValueError("Sigma must be between 0 and 100")
            return {**payload, **self.store(ndimage.gaussian_filter(image.astype(np.float32), (sigma, sigma, 0) if image.ndim == 3 else sigma), metadata)}
        if operation == "background":
            sigma = float(params.get("sigma", 20))
            if not 0 < sigma <= 100:
                raise ValueError("Background sigma must be between 0 and 100")
            data = image.astype(np.float32)
            return {**payload, **self.store(np.maximum(data-ndimage.gaussian_filter(data, (sigma, sigma, 0) if image.ndim == 3 else sigma), 0), metadata)}
        if operation == "threshold":
            value = float(params.get("threshold", 250))
            return {**payload, **self.store(intensity_image(image) > value, {**metadata, "threshold": value})}
        if operation == "measure":
            labels, count = ndimage.label(intensity_image(image) > 0)
            sizes = np.bincount(labels.ravel())[1:]
            minimum = int(params.get("min_area", 10))
            if minimum < 1:
                raise ValueError("Minimum area must be positive")
            objects = [{"label": i+1, "area_px": int(size)} for i, size in enumerate(sizes) if size >= minimum]
            return {**payload, "object_count": len(objects), "objects": objects,
                    "mean_intensity": float(image.mean())}
        if operation == "save":
            filename = str(params.get("filename", "image.tif"))
            if Path(filename).name != filename or not filename.lower().endswith((".tif", ".tiff")):
                raise ValueError("Use a TIFF filename without directories")
            directory = params.get('directory')
            output_dir = Path(directory).expanduser().resolve() if directory else self.output_dir
            if not output_dir.is_dir():
                raise ValueError(f'Image output directory does not exist or is not a folder: {output_dir}')
            target = save_tiff(image, metadata, output_dir, filename,
                               timestamp_names=bool(params.get('timestamp_filename')))
            return {**payload, "saved_path": target}
        raise ValueError(f"Unknown operation: {operation}")
