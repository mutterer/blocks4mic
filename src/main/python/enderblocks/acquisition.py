"""Cancelable acquisitions with bounded frame delivery and a single camera owner."""
from collections import OrderedDict
from queue import Queue, Full, Empty
from threading import Event, RLock, Thread
from time import monotonic, time
from uuid import uuid4
import math


class Acquisitions:
    def __init__(self, engine):
        self.engine = engine
        self.lock = RLock()
        self.jobs = OrderedDict()
        self.active = None

    def start(self, params):
        if self.engine.closed.is_set():
            raise ValueError('Application is shutting down')
        params = dict(params)
        source = params.get('source', 'snap')
        if source not in ('snap', 'simulate'):
            raise ValueError('Source must be snap or simulate')
        frames = params.get('frames', 10)
        if isinstance(frames, bool) or int(frames) != frames or not 0 <= int(frames) <= 100000:
            raise ValueError('Frames must be an integer from 0 (continuous) to 100000')
        frames = int(frames)
        interval = float(params.get('interval', 1))
        if not math.isfinite(interval) or not 0.02 <= interval <= 86400:
            raise ValueError('Interval must be between 0.02 and 86400 seconds')
        exposure = self.engine.number(params.get('exposure', 50), 'Exposure', 0.001, 60000)
        if not isinstance(params.get('save', True), bool):
            raise ValueError('save must be true or false')
        with self.lock:
            if self.active:
                raise ValueError('An acquisition is already running. Stop it before starting another.')
            key = uuid4().hex
            job = dict(id=key, status='running', frames=0, error=None, cancel=Event(),
                       queue=Queue(maxsize=4), touched=monotonic())
            self.jobs[key] = job
            self.active = key
            while len(self.jobs) > 16:
                self.jobs.popitem(last=False)
            Thread(target=self._run, args=(job, params, source, frames, interval, exposure), daemon=True).start()
        return {'job_id': key, 'status': 'running'}

    def _wait(self, job, delay):
        deadline = monotonic() + max(0, delay)
        while not job['cancel'].is_set():
            if monotonic() - job['touched'] > 30:
                raise TimeoutError('Acquisition consumer disconnected for 30 seconds')
            remaining = deadline - monotonic()
            if remaining <= 0:
                return False
            job['cancel'].wait(min(remaining, .2))
        return True

    def _run(self, job, params, source, frames, interval, exposure):
        try:
            start = monotonic()
            index = 0
            while not frames or index < frames:
                if self._wait(job, start + index * interval - monotonic()):
                    break
                navigation = getattr(self.engine, 'navigation', None)
                if navigation and navigation.snapshot()['running']:
                    job['cancel'].wait(.02)
                    continue
                with self.engine.lock:
                    if job['cancel'].is_set():
                        break
                    if navigation and navigation.snapshot()['running']:
                        continue
                    payload = self.engine._execute(source, {'exposure': exposure, 'capture_metadata': bool(params.get('save', True))}, None)
                    payload['series'] = {'job_id': job['id'], 'index': index,
                                         'elapsed_s': monotonic()-start, 'timestamp': time(),
                                         'parameters': {**params, 'source': source, 'frames': frames,
                                                        'interval': interval, 'exposure': exposure,
                                                        'save': bool(params.get('save', True))}}
                    with self.engine.image_lock:
                        image, metadata = self.engine.images[payload['image_id']]
                        metadata = {**metadata, 'series': payload['series']}
                        self.engine.images[payload['image_id']] = (image, metadata)
                        self.engine.preview = (payload['image_id'], image, metadata)
                        payload['metadata'] = metadata
                    if params.get('save', True):
                        payload = self.engine._execute('save', {'filename': 'frame.tif'}, payload)
                # Saving precedes delivery: finite series larger than the image cache remain on disk.
                while not job['cancel'].is_set():
                    try:
                        job['queue'].put({'kind': 'frame', 'payload': payload}, timeout=.2)
                        break
                    except Full:
                        self._wait(job, 0)
                index += 1
                with self.lock:
                    job['frames'] = index
            with self.lock:
                job['status'] = 'cancelled' if job['cancel'].is_set() else 'completed'
        except Exception as exc:
            with self.lock:
                job['status'], job['error'] = 'error', str(exc)
        finally:
            with self.lock:
                self.active = None

    def next(self, key):
        with self.lock:
            if key not in self.jobs:
                raise ValueError('Unknown or expired acquisition job')
            job = self.jobs[key]
            job['touched'] = monotonic()
            try:
                return job['queue'].get_nowait()
            except Empty:
                return {'kind': 'status', 'payload': self._status(job)}

    def _status(self, job):
        return {key: job[key] for key in ('status', 'frames', 'error')} | {'job_id': job['id']}

    def status(self):
        with self.lock:
            return self._status(self.jobs[self.active]) if self.active else {'status': 'idle'}

    def stop(self, key=None):
        with self.lock:
            key = key or self.active
            if not key:
                return {'status': 'idle'}
            if key not in self.jobs:
                raise ValueError('Unknown acquisition job')
            job = self.jobs[key]
            job['cancel'].set()
            if job['status'] == 'running':
                job['status'] = 'stopping'
            return self._status(job)
