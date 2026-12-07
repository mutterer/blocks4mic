import time
import struct
import zlib
import numpy as np
import pytest
import tifffile
from enderblocks.engine import Engine
from enderblocks.imaging import png_bytes, display_image


class FakeCore:
    def __init__(self):
        self.x, self.y, self.z = 10., 20., 2.
        self.moves, self.waited = [], []
        self.fail_snap = False
    def get_xy_stage_device(self): return 'XY'
    def get_focus_device(self): return 'Z'
    def get_auto_focus_device(self): return 'AF'
    def get_x_position(self): return self.x
    def get_y_position(self): return self.y
    def get_position(self): return self.z
    def set_xy_position(self, x, y):
        self.moves.append(('xy', x, y))
        self.x, self.y = x, y
    def set_position(self, z):
        self.moves.append(('z', z))
        self.z = z
    def wait_for_device(self, name): self.waited.append(name)
    def full_focus(self): self.z = 1.
    def set_exposure(self, value): self.exposure = value
    def snap_image(self):
        if self.fail_snap: raise RuntimeError('camera failure')
    def get_tagged_image(self):
        amplitude = 1000*np.exp(-(self.z-1)**2)
        pixels = (np.indices((8, 8)).sum(axis=0) % 2 * amplitude).astype(np.uint16)
        return type('Tagged', (), {'pix':pixels.ravel(), 'tags':{'Height':8,'Width':8}})()


@pytest.fixture
def engine(tmp_path):
    engine = Engine(tmp_path)
    engine.core = FakeCore()
    return engine


def test_stage_read_relative_move_and_preflight(engine):
    assert engine.execute('stage', {}, None)['stage'] == {'x_um':10., 'y_um':20., 'z_um':2.}
    result = engine.execute('stage', {'action':'move', 'mode':'relative', 'x':5, 'z':-1}, {'keep':True})
    assert result['stage'] == {'x_um':15., 'y_um':20., 'z_um':1.}
    assert result['keep']
    assert engine.core.waited == ['XY', 'Z']
    before = list(engine.core.moves)
    with pytest.raises(ValueError, match='outside'):
        engine.execute('stage', {'action':'move','x':30,'z':200,'limits':{'z':[0,100]}}, None)
    with pytest.raises(ValueError, match='finite'):
        engine.execute('stage', {'action':'move','x':float('nan')}, None)
    assert engine.core.moves == before


def test_autofocus_device_and_image(engine):
    result = engine.execute('autofocus', {'method':'device'}, None)
    assert result['autofocus']['z_um'] == 1
    engine.core.z = 2
    result = engine.execute('autofocus', {'method':'image','range_um':4,'step_um':1,'z_min':0,'z_max':4}, None)
    assert result['autofocus']['z_um'] == 1
    assert len(result['autofocus']['scores']) == 5
    assert engine.core.z == 1
    assert engine.preview_snapshot()[1].shape == (8,8)


def test_autofocus_failure_restores_position(engine):
    engine.core.fail_snap = True
    with pytest.raises(RuntimeError, match='camera failure'):
        engine.execute('autofocus', {'method':'image'}, None)
    assert engine.core.z == 2
    engine.core.moves.clear()
    with pytest.raises(ValueError, match='Z limits'):
        engine.execute('autofocus', {'method':'image','z_min':1}, None)
    assert engine.core.moves == []


def events(engine, job_id):
    deadline = time.monotonic()+10
    while time.monotonic() < deadline:
        event = engine.execute('series_next', {'job_id':job_id}, None)
        if event['kind'] == 'frame':
            yield event
        elif event['payload']['status'] not in ('running','stopping'):
            yield event
            return
        time.sleep(.005)
    pytest.fail('Acquisition did not terminate')


def test_series_saves_beyond_cache_and_delivers_order(engine):
    engine.max_images = 2
    result = engine.execute('series_start', {'frames':5,'interval':.02,'save':True}, None)
    received = list(events(engine, result['job_id']))
    frames = [event['payload'] for event in received if event['kind']=='frame']
    assert [frame['series']['index'] for frame in frames] == list(range(5))
    assert received[-1]['payload']['status'] == 'completed'
    for frame in frames:
        assert tifffile.imread(frame['saved_path']).shape == (8,8)
    assert len(engine.images) == 2


def test_cancel_and_camera_reservation(engine):
    job = engine.execute('series_start', {'frames':100,'interval':.1,'save':False}, None)['job_id']
    try:
        with pytest.raises(ValueError, match='reserved'):
            engine.execute('stage', {'action':'move','x':100}, None)
        with pytest.raises(ValueError, match='already running'):
            engine.execute('series_start', {}, None)
        engine.execute('stop', {'job_id':job}, None)
        received = list(events(engine, job))
        assert received[-1]['payload']['status'] == 'cancelled'
        assert received[-1]['payload']['frames'] < 100
    finally:
        engine.acquisitions.stop(job)


def test_disconnect_cancels_job(engine):
    job = engine.execute('series_start', {'frames':0,'interval':.02,'save':False}, None)['job_id']
    engine.acquisitions.jobs[job]['touched'] -= 31
    deadline = time.monotonic()+3
    while engine.acquisitions.active and time.monotonic() < deadline:
        time.sleep(.01)
    assert engine.acquisitions.jobs[job]['status'] == 'error'
    assert 'disconnected' in engine.acquisitions.jobs[job]['error']


def test_acquisition_error_propagates(engine):
    engine.core.fail_snap = True
    job = engine.execute('series_start', {'frames':2}, None)['job_id']
    result = list(events(engine, job))[-1]['payload']
    assert result['status'] == 'error'
    assert 'camera failure' in result['error']


def test_scripts_transform_image_and_return_json(engine):
    original = np.arange(16, dtype=np.uint16).reshape(4,4)
    payload = engine.store(original, {'source':'test'})
    result = engine.execute('script', {'code':'import math\nimage = image.astype(np.float32) * 2\nresult = {"mean": float(image.mean())}\nprint("finished")'}, payload)
    assert result['result']['mean'] == 15
    assert 'finished' in result['script_stdout']
    np.testing.assert_array_equal(engine.images[result['image_id']][0], original*2)
    np.testing.assert_array_equal(engine.images[payload['image_id']][0], original)
    assert engine.execute('script', {'code':'result = {"answer": 42}'}, None)['result'] == {'answer':42}


def test_script_failure_timeout_and_invalid_image(engine):
    with pytest.raises(ValueError, match='deliberate'):
        engine.execute('script', {'code':'raise RuntimeError("deliberate")'}, None)
    with pytest.raises(ValueError, match='exceeded'):
        engine.execute('script', {'code':'while True: pass', 'timeout':.2}, None)
    with pytest.raises(ValueError, match='numeric 2D'):
        engine.execute('script', {'code':'image = np.zeros((2,2,2))'}, None)


def test_display_is_finite_grayscale_and_does_not_modify_pixels():
    image = np.array([[0, 10], [float('nan'), float('inf')]], dtype=np.float32)
    original = image.copy()
    pixels, low, high = display_image(image)
    assert pixels.dtype == np.uint8
    np.testing.assert_array_equal(image, original)
    png = png_bytes(np.arange(6).reshape(2,3))
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    width, height = struct.unpack('!II', png[16:24])
    assert (width,height) == (3,2)
    offset = 8
    chunks = {}
    while offset < len(png):
        length = struct.unpack('!I', png[offset:offset+4])[0]
        chunks[png[offset+4:offset+8]] = png[offset+8:offset+8+length]
        offset += 12+length
    assert len(zlib.decompress(chunks[b'IDAT'])) == 8


def test_processing_preserves_frame_context_and_tiff_metadata(engine):
    job = engine.execute('series_start', {'frames':1,'save':True}, None)['job_id']
    frame = list(events(engine, job))[0]['payload']
    with tifffile.TiffFile(frame['saved_path']) as tiff:
        import json
        metadata = json.loads(tiff.pages[0].description)
        assert metadata['series']['index'] == 0
        assert metadata['series']['parameters']['interval'] == 1
        assert metadata['series']['parameters']['exposure'] == 50
        assert metadata['series']['parameters']['save'] is True
    processed = engine.execute('gaussian', {}, frame)
    assert processed['series'] == frame['series']
    assert processed['metadata']['series']['job_id'] == job


def test_shutdown_terminates_active_script(engine):
    from threading import Thread
    errors = []
    def run():
        try:
            engine.execute('script', {'code':'import time\ntime.sleep(60)', 'timeout':120}, None)
        except ValueError as exc:
            errors.append(str(exc))
    worker = Thread(target=run)
    worker.start()
    deadline = time.monotonic()+3
    while not engine.script_processes and time.monotonic() < deadline:
        time.sleep(.01)
    assert engine.script_processes
    engine.close()
    worker.join(3)
    assert not worker.is_alive()
    assert errors and 'script failed' in errors[0]
    with pytest.raises(ValueError, match='shutting down'):
        engine.execute('series_start', {}, None)
