"""Display conversion leaves the scientific image and its bit depth unchanged."""
import struct
import zlib
import numpy as np


def display_image(image):
    stride = max(1, int(np.ceil(max(image.shape) / 1024)))
    data = np.asarray(image[::stride, ::stride], dtype=np.float32)
    finite = data[np.isfinite(data)]
    low, high = (np.percentile(finite, [1, 99.5]) if finite.size else (0., 1.))
    if high <= low:
        high = low + 1
    pixels = np.ascontiguousarray(np.clip(np.nan_to_num((data-low)/(high-low), nan=0., posinf=1., neginf=0.), 0, 1)*255, dtype=np.uint8)
    return pixels, float(low), float(high)


def png_bytes(image):
    pixels, _, _ = display_image(image)
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind+data))
    height, width = pixels.shape[:2]
    raw = b''.join(b'\0'+row.tobytes() for row in pixels)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2 if pixels.ndim == 3 else 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
