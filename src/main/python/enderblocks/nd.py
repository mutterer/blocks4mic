"""Append-only image builders with explicit NumPy XYCZT axis order."""
from copy import deepcopy
import numpy as np


def as_xyczt(image):
    if image.ndim == 5:
        return image
    if image.ndim == 2:
        return image.T[:, :, None, None, None]
    if image.ndim == 3 and image.shape[2] == 3:
        return image.transpose(1, 0, 2)[:, :, :, None, None]
    raise ValueError('nD builder expects a camera image or an XYCZT array')


def append_image(previous, image, axis):
    incoming = as_xyczt(image)
    if previous is None:
        return incoming.copy()
    dimension = 'XYCZT'.index(axis)
    if previous.dtype != incoming.dtype or any(
            a != b for i, (a, b) in enumerate(zip(previous.shape, incoming.shape)) if i != dimension):
        raise ValueError('nD builder inputs must have matching dtype and dimensions except the append axis')
    return np.concatenate((previous, incoming), axis=dimension)


def build(runner, node, context):
    payload = runner.last_image
    if not payload or payload.get('image_id') not in runner.engine.images:
        raise ValueError('Acquire an image before using nD builder')
    axis = node['axis']
    # Inner builders restart for each outer-loop iteration. This permits
    # C inside Z inside T, with each outer builder consuming the inner stack.
    indices = ('position_index', 'list_index', 'time_index', 'z_index', 'channel_index')
    # The dropdown selects the array axis, independently of the loop type.
    own = next((key for key in reversed(context) if key in indices), None)
    scope = tuple((key, context[key]) for key in
                  indices
                  if key in context and key != own)
    # Builder blocks in the same dimension and nesting level contribute to
    # the same image, including a hand-written Acquire -> C -> Acquire -> C
    # sequence. Keep inner and outer accumulators separate for nesting.
    key = (axis, tuple(name for name, _ in scope))
    previous = runner.nd_builders.get(key)
    with runner.engine.image_lock:
        image, metadata = runner.engine.images[payload['image_id']]
    array = append_image(previous[1] if previous and previous[0] == scope else None, image, axis)
    record = deepcopy(metadata)
    source_axis = metadata.get('nd_builder_axis')
    source_scope = metadata.get('nd_builder_scope')
    record.update(axes='XYCZT', nd_builder_axis=axis)
    record['nd_builder_scope'] = list(key[1])
    record['nd_shape'] = list(array.shape)
    result = runner.engine.store(array, record)
    runner.nd_builders[key] = (scope, array)
    # Once an outer dimension consumes an inner stack, start a fresh inner
    # stack next time. This also supports explicit sibling C blocks inside Z.
    if source_axis in ('C', 'Z', 'T') and source_axis != axis and isinstance(source_scope, list):
        runner.nd_builders.pop((source_axis, tuple(source_scope)), None)
    return result
