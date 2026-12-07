"""TIFF descriptions mirrored into ImageJ Info for Fiji macro compatibility."""
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import math
from uuid import uuid4
import numpy as np
import tifffile


def utc_now():
    return datetime.now(timezone.utc)


def json_value(value):
    if isinstance(value, Mapping):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_value(value.tolist())
    if isinstance(value, np.generic):
        return json_value(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def index_prefix(metadata):
    indices = metadata.get('indices', metadata.get('experiment', {}))
    parts = []
    for label, key in (('p', 'position_index'), ('c', 'channel_index'),
                       ('z', 'z_index'), ('t', 'time_index')):
        value = indices.get(key)
        if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)) and value >= 0:
            parts.append(f'{label}{value:03d}')
    return '_'.join(parts)+'_' if parts else 'img_'


def save_tiff(image, metadata, output_dir, filename, timestamp_names=False):
    saved_at = utc_now()
    prefix = index_prefix(metadata) if timestamp_names else ''
    while True:
        name = (prefix+saved_at.strftime('%Y%m%dT%H%M%S_%fZ')+'.tif' if timestamp_names
                else f'{Path(filename).stem}-{uuid4().hex[:12]}.tif')
        target = output_dir / name
        try:
            handle = target.open('xb')
            break
        except FileExistsError:
            saved_at += timedelta(microseconds=1)
    try:
        record = json_value(metadata)
        # tifffile recognizes JSON descriptions as shaped metadata and requires shape.
        record['shape'] = list(image.shape)
        record['axes'] = 'XYCZT' if image.ndim == 5 else 'YXS' if image.ndim == 3 else 'YX'
        record['image'] = {'shape': list(image.shape), 'dtype': str(image.dtype),
                           'width': image.shape[0 if image.ndim == 5 else 1], 'height': image.shape[1 if image.ndim == 5 else 0]}
        record['file'] = {'filename': name, 'directory': str(output_dir),
                          'saved_at_utc': saved_at.isoformat().replace('+00:00', 'Z')}
        description = json.dumps(record, ensure_ascii=True, allow_nan=False, sort_keys=True, indent=2)
        # A JSON ImageDescription alone does not reliably populate ImageJ's Info.
        # Store the identical text in the ImageJ private metadata tags as well.
        info_tags = tifffile.imagej_metadata_tag({'Info': description}, '<')
        with handle:
            tifffile.imwrite(handle, image, description=description, metadata=None,
                             byteorder='<', extratags=info_tags)
    except Exception:
        handle.close()
        target.unlink(missing_ok=True)
        raise
    return str(target)
