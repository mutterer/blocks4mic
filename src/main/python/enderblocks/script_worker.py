"""Runs trusted user Python in a separate, time-limited process (not a sandbox)."""
import json
from pathlib import Path
import sys
import numpy as np
from scipy import ndimage
import tifffile
from .camera import intensity_image


def main():
    folder = Path(sys.argv[1])
    request = json.loads((folder / 'request.json').read_text())
    image_path = folder / 'input.npy'
    raw_image = np.load(image_path, allow_pickle=False) if image_path.exists() else None
    namespace = {'rgb_image': raw_image if raw_image is not None and raw_image.ndim == 3 else None, '__name__': '__main__', 'np': np, 'ndimage': ndimage, 'tifffile': tifffile,
                 'image': (raw_image if raw_image.ndim == 5 else intensity_image(raw_image)) if raw_image is not None else None,
                 'payload': request['payload'], 'metadata': request['metadata'],
                 'params': request['params'], 'inputs': request['params'].get('inputs'), 'result': None}
    exec(compile(request['code'], '<workflow-python>', 'exec'), namespace)
    image = namespace.get('image')
    if image is not None:
        image = np.asarray(image)
        if not (image.ndim in (2, 5) or (image.ndim == 3 and image.shape[2] == 3)) or image.size == 0 or image.dtype.kind not in 'buif':
            raise ValueError('Script image must be a nonempty numeric 2D grayscale, 3D RGB, or 5D XYCZT array')
        np.save(folder / 'output.npy', image, allow_pickle=False)
    response = {'result': namespace.get('result'), 'metadata': namespace['metadata']}
    if not isinstance(response['metadata'], dict):
        raise ValueError('metadata must be a dictionary')
    (folder / 'response.json').write_text(json.dumps(response, allow_nan=False))


if __name__ == '__main__':
    main()
