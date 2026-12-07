import numpy as np
import pytest
import tifffile
from enderblocks.engine import Engine


def test_pipeline_and_save(tmp_path):
    engine = Engine(tmp_path)
    image = np.zeros((20, 20), dtype=np.uint16)
    image[2:6, 2:6] = 1000
    payload = engine.store(image)
    mask = engine.execute('threshold', {'threshold': 200}, payload)
    result = engine.execute('measure', {'min_area': 10}, mask)
    assert result['object_count'] == 1
    assert result['objects'][0]['area_px'] == 16
    saved = engine.execute('save', {'filename': 'sample.tif'}, payload)
    np.testing.assert_array_equal(tifffile.imread(saved['saved_path']), image)
    with pytest.raises(ValueError):
        engine.execute('save', {'filename': '../outside.tif'}, payload)


def test_micro_manager_camera(tmp_path):
    class FakeCore:
        def get_xy_stage_device(self): return ''
        def get_focus_device(self): return ''
        def set_exposure(self, value): self.exposure = value
        def snap_image(self): self.snapped = True
        def get_tagged_image(self):
            return type('Tagged', (), {'pix':np.arange(12, dtype=np.uint16), 'tags':{'Height':3,'Width':4}})()
    engine = Engine(tmp_path)
    engine.core = FakeCore()
    result = engine.execute('snap', {'exposure': 20}, None)
    assert result['shape'] == [3, 4]
    assert engine.core.snapped and engine.core.exposure == 20


def test_processing_and_expiration(tmp_path):
    engine = Engine(tmp_path, max_images=2)
    first = engine.execute('simulate', {}, None)
    blurred = engine.execute('gaussian', {'sigma': 2}, first)
    background = engine.execute('background', {'sigma': 20}, blurred)
    assert background['dtype'] == 'float32'
    with pytest.raises(ValueError, match='expired'):
        engine.execute('measure', {}, first)
