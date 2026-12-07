"""Decode MMCore buffers, including native BGRx DemoCamera color frames."""
import numpy as np


def tagged_image_array(tagged):
    height, width = int(tagged.tags['Height']), int(tagged.tags['Width'])
    pixels = np.asarray(tagged.pix)
    count = height * width
    kind = str(tagged.tags.get('PixelType', '')).upper()
    rgb = 'RGB' in kind or (pixels.size == count*4 and pixels.dtype.itemsize in (1, 2))
    if rgb:
        depth = 2 if '64' in kind else 1 if '32' in kind else pixels.nbytes // (count*4)
        if depth not in (1, 2) or pixels.nbytes != count*4*depth:
            raise ValueError(f'Invalid Micro-Manager {kind or "RGB"} buffer: {pixels.nbytes} bytes for {width} × {height}')
        # MMCore exposes B,G,R,padding components or packed integer pixels.
        components = np.ascontiguousarray(pixels).view(np.dtype(f'<u{depth}')).reshape(height, width, 4)
        return np.ascontiguousarray(components[..., [2, 1, 0]])
    if pixels.size != count:
        raise ValueError(f'Invalid Micro-Manager image buffer: {pixels.size} values for {width} × {height} ({kind or "unknown pixel type"})')
    # Java byte/short buffers may be signed; the camera samples are unsigned.
    if pixels.dtype.kind == 'i' and (pixels.dtype.itemsize in (1, 2) or 'GRAY' in kind):
        pixels = pixels.view(np.dtype(f'u{pixels.dtype.itemsize}'))
    return pixels.reshape(height, width)


def intensity_image(image):
    """Keep single-channel pseudocolor intensities when analyzing an RGB frame."""
    if image.ndim == 5:
        return image.max(axis=(2, 3, 4)).T
    return image.max(axis=-1) if image.ndim == 3 else image
