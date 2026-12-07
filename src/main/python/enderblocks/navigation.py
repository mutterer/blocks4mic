"""Eased, cancellable XY navigation from calibrated preview images."""
from copy import deepcopy
from threading import Event, Thread
from time import monotonic
import math


class StageNavigation:
    def __init__(self, engine):
        self.engine = engine
        self.lock = engine.acquisitions.lock
        self.cancel = Event()
        self.thread = None
        self.state = {'running': False, 'status': 'idle', 'error': None}

    def snapshot(self):
        with self.lock:
            return deepcopy(self.state)

    def stop(self):
        self.cancel.set()

    def start(self, source, x, y, frame_id, exposure=50, duration=.6):
        x = self.engine.number(x, 'Target X')
        y = self.engine.number(y, 'Target Y')
        exposure = self.engine.number(exposure, 'Exposure', .001, 60000)
        duration = self.engine.number(duration, 'Navigation duration', .05, 5)
        with self.lock:
            if self.engine.closed.is_set():
                raise ValueError('Application is closing')
            if self.engine.runner.snapshot()['running']:
                raise ValueError('Stop the experiment before moving from the image')
            if self.state['running']:
                raise ValueError('Wait for the current stage move to finish')
            with self.engine.image_lock:
                if frame_id not in self.engine.images:
                    raise ValueError('Acquire a fresh image before navigating')
                metadata = self.engine.images[frame_id][1]
                expected = {'snap': 'Micro-Manager', 'simulate': 'simulation'}.get(source)
                if expected is None or metadata.get('source') != expected:
                    raise ValueError('Select the camera source of the displayed image before navigating')
                if not metadata.get('pixel_to_stage'):
                    raise ValueError('Configure the pixel-size affine calibration in Micro-Manager before image navigation')
                stage = metadata.get('stage', {})
                if not all(isinstance(stage.get(axis), (int, float)) and math.isfinite(stage[axis])
                           for axis in ('x_um', 'y_um')):
                    raise ValueError('Acquire an image with valid XY stage coordinates before navigating')
            self.cancel.clear()
            self.state = {'running': True, 'status': 'moving', 'error': None, 'target': {'x': x, 'y': y}}
            self.thread = Thread(target=self._move, args=(source, x, y, exposure, duration), daemon=True)
            self.thread.start()
            return deepcopy(self.state)

    def _move(self, source, x, y, exposure, duration):
        try:
            with self.engine.lock:
                core = self.engine.core_for(source)
                device = core.get_xy_stage_device()
                if not device:
                    raise ValueError('Configure an XY stage in Micro-Manager')
                original_x, original_y = float(core.get_x_position()), float(core.get_y_position())
            started = monotonic()
            while not self.cancel.is_set() and not self.engine.closed.is_set():
                progress = min(1., (monotonic()-started)/duration)
                eased = progress*progress*(3-2*progress)
                with self.engine.lock:
                    if self.cancel.is_set() or self.engine.closed.is_set():
                        break
                    core.set_xy_position(original_x+(x-original_x)*eased, original_y+(y-original_y)*eased)
                    core.wait_for_device(device)
                    # Acquire only at the final target, never at intermediate
                    # easing positions. Live acquisition resumes after this move.
                    if progress == 1 and not self.engine.acquisitions.active and not self.cancel.is_set():
                        self.engine._execute(source, {'exposure': exposure}, None)
                if progress == 1:
                    break
                if self.cancel.wait(.02):
                    break
            with self.lock:
                self.state['status'] = 'cancelled' if self.cancel.is_set() or self.engine.closed.is_set() else 'completed'
        except Exception as exc:
            with self.lock:
                self.state.update(status='error', error=str(exc))
        finally:
            with self.lock:
                self.state['running'] = False
