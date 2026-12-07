"""Requests from the Appose Qt worker to its parent Fiji process."""
from threading import Event, Lock
from time import monotonic
from uuid import uuid4
from multiprocessing import shared_memory
import numpy as np

_task = None
_pending = {}
_lock = Lock()


def configure(task):
    global _task
    _task = task


def receive(request_id, response):
    # Appose executes this callback on a worker thread while Qt owns the main thread.
    with _lock:
        pending = _pending.get(request_id)
        if pending is not None:
            pending['response'] = response
            pending['event'].set()


def request(kind, image, metadata, timeout, cancel=None, **parameters):
    if _task is None:
        raise RuntimeError('Launch Blocks4Mic from Fiji: Plugins > Blocks4Mic > Blocks4Mic')
    request_id = uuid4().hex
    pending = {'event': Event(), 'response': None}
    # Python owns this allocation. Java attaches through Appose SharedMemory and
    # copies into ImageJ's native arrays; acknowledgement precedes unlink/close.
    if image.dtype == np.bool_:
        pixels = np.ascontiguousarray(image, dtype=np.uint8)
    elif image.dtype.name in ('uint8', 'uint16', 'float32'):
        pixels = np.ascontiguousarray(image, dtype=image.dtype.newbyteorder('<'))
    elif image.dtype.kind in 'uif':
        pixels = np.ascontiguousarray(image, dtype='<f4')
    else:
        raise ValueError('Fiji needs a numeric grayscale or RGB image')
    memory = shared_memory.SharedMemory(create=True, size=pixels.nbytes)
    with _lock:
        _pending[request_id] = pending
    try:
        mapped = np.ndarray(pixels.shape, dtype=pixels.dtype, buffer=memory.buf)
        mapped[...] = pixels
        del mapped
        _task.update(info={'kind': kind, 'id': request_id, 'metadata': metadata,
                          'image': {'name': memory.name, 'nbytes': pixels.nbytes,
                                    'dtype': pixels.dtype.name, 'shape': list(pixels.shape)},
                          **parameters})
        deadline = monotonic() + timeout
        reason = None
        while not pending['event'].wait(.05):
            if (cancel is not None and cancel.is_set()) or _task.cancel_requested:
                reason = 'Fiji processing cancelled'
            elif monotonic() >= deadline:
                reason = f'Fiji processing exceeded {timeout:g} seconds'
            if reason:
                _task.update(info={'kind': 'cancel_macro', 'id': request_id})
                # A shared Fiji JVM cannot be killed. Wait for the macro's acknowledgement
                # before releasing its temporary input image and the hardware reservation.
                while not pending['event'].wait(.05):
                    pass
                break
        response = pending['response']
        if reason:
            raise ValueError(reason)
        if response.get('error'):
            raise ValueError('Fiji macro failed: ' + response['error'])
        return response.get('results', {})
    finally:
        with _lock:
            _pending.pop(request_id, None)
        memory.close()
        memory.unlink()


def disconnected():
    with _lock:
        for pending in _pending.values():
            pending['response'] = {'error': 'The host Fiji connection closed'}
            pending['event'].set()
