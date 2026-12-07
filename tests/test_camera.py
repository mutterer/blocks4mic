"""MMCore byte, short and packed color buffer compatibility."""
from types import SimpleNamespace
import numpy as np
import pytest
import tifffile
from enderblocks.camera import tagged_image_array
from enderblocks.engine import Engine
from enderblocks.imaging import display_image, png_bytes


def tagged(pixels, kind, width=2, height=1):
    return SimpleNamespace(pix=pixels, tags={'Width': width, 'Height': height, 'PixelType': kind})


@pytest.mark.parametrize('depth,kind', [(1, 'RGB32'), (2, 'RGB64')])
@pytest.mark.parametrize('packed', [False, True])
def test_native_bgrx_buffers_decode_as_rgb(depth, kind, packed):
    scale = 1 if depth == 1 else 900
    values = np.array([[11*scale, 22*scale, 33*scale, 0], [44*scale, 55*scale, 66*scale, 0]], dtype=f'<u{depth}')
    source = values.view(f'<i{depth*4}') if packed else values.view(f'<i{depth}')
    image = tagged_image_array(tagged(source, kind))
    np.testing.assert_array_equal(image, np.array([[[33, 22, 11], [66, 55, 44]]])*scale)
    assert image.dtype == np.dtype(f'u{depth}')


@pytest.mark.parametrize('depth', [1, 2])
def test_signed_java_mono_preserves_unsigned_samples(depth):
    raw = np.array([0, 2**(depth*8)-1], dtype=f'u{depth}')
    decoded = tagged_image_array(tagged(raw.view(f'i{depth}'), f'GRAY{depth*8}'))
    np.testing.assert_array_equal(decoded, raw.reshape(1, 2))
    assert decoded.dtype == raw.dtype


def test_buffer_errors_are_descriptive():
    with pytest.raises(ValueError, match='Invalid Micro-Manager RGB32 buffer'):
        tagged_image_array(tagged(np.zeros(3, dtype='u1'), 'RGB32'))
    with pytest.raises(ValueError, match='Invalid Micro-Manager image buffer'):
        tagged_image_array(tagged(np.zeros(3, dtype='u1'), 'GRAY8'))


@pytest.mark.parametrize('depth', [1, 2])
def test_color_acquisition_save_preview_and_existing_python_detector(tmp_path, depth):
    from enderblocks.samples import OBJECT_DETECTION
    # A blue-only specimen tests native channel order and the 2D detector path.
    bgrx = np.zeros((64, 64, 4), dtype=f'u{depth}')
    bgrx[24:34, 24:34, 0] = 200
    class Camera:
        def get_xy_stage_device(self): return ''
        def get_focus_device(self): return ''
        def set_exposure(self, value): pass
        def snap_image(self): pass
        def get_tagged_image(self):
            return tagged(bgrx.ravel(), 'RGB32' if depth == 1 else 'RGB64', 64, 64)
    engine = Engine(tmp_path)
    engine.core = Camera()
    try:
        frame = engine.execute('snap', {}, None)
        rgb = engine.images[frame['image_id']][0]
        assert frame['shape'] == [64, 64, 3]
        assert rgb[28, 28].tolist() == [0, 0, 200]
        saved = engine.execute('save', {'filename': 'color.tif'}, frame)
        np.testing.assert_array_equal(tifffile.imread(saved['saved_path']), rgb)
        pixels, _, _ = display_image(rgb)
        assert pixels.shape == (64, 64, 3)
        assert png_bytes(rgb)[25] == 2  # Truecolor PNG header.
        processed = engine.run_script({'code': OBJECT_DETECTION, 'timeout': 10}, frame)
        assert processed['result']['number_of_objects'] == 1
        raw_result = engine.run_script({'code': 'assert rgb_image.ndim == 3\nimage = rgb_image\nresult = image.shape[2]', 'timeout': 10}, frame)
        assert raw_result['result'] == 3
        np.testing.assert_array_equal(engine.images[raw_result['image_id']][0], rgb)
    finally:
        engine.close()
