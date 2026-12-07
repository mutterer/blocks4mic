"""Stage position lists using the scan orders in enderscopy.scan_patterns."""
import numpy as np
from enderblocks.engine import Engine


PATTERNS = ('raster', 'snake', 'random', 'spiral')


def validate_pattern(spec):
    if spec.get('pattern') not in PATTERNS:
        raise ValueError('Unknown scan pattern')
    for key in ('cols', 'rows', 'count'):
        value = spec.get(key)
        if type(value) is not int or not 1 <= value <= 10000:
            raise ValueError(f'Pattern {key} must be an integer from 1 to 10000')
    if spec['pattern'] in ('raster', 'snake') and spec['cols'] * spec['rows'] > 10000:
        raise ValueError('Patterns must contain at most 10000 positions')
    if type(spec.get('seed')) is not int or not 0 <= spec['seed'] <= 2**32-1:
        raise ValueError('Pattern seed must be an integer from 0 to 4294967295')
    for key in ('step_x', 'step_y'):
        if type(spec.get(key)) not in (int, float):
            raise ValueError('Pattern spacing must be numeric')
        Engine.number(spec[key], key)


def generate_pattern(spec, origin):
    validate_pattern(spec)
    if not isinstance(origin, dict) or any(type(origin.get(axis)) not in (int, float) for axis in ('x', 'y', 'z')):
        raise ValueError('Pattern origin must be an XYZ position')
    origin = {axis: Engine.number(origin[axis], f'Origin {axis}') for axis in ('x', 'y', 'z')}
    kind, count = spec['pattern'], spec['count']
    if kind in ('raster', 'snake'):
        points = [(x, y) for y in range(spec['rows'])
                  for x in (range(spec['cols']-1, -1, -1) if kind == 'snake' and y % 2 else range(spec['cols']))]
    elif kind == 'random':
        # Match the reference's seeded sequence without changing NumPy's global RNG.
        rng = np.random.RandomState(spec['seed'])
        points = zip(rng.uniform(0, 180, count), rng.uniform(0, 180, count))
    else:
        points = [(0, 0)]
        x = y = direction = 0
        length = 1
        directions = ((1, 0), (0, 1), (-1, 0), (0, -1))
        while len(points) < count:
            dx, dy = directions[direction]
            for _ in range(min(length, count-len(points))):
                x, y = x+dx, y+dy
                points.append((x, y))
            direction = (direction+1) % 4
            if direction % 2 == 0:
                length += 1
    return [dict(name=f'{kind.title()} {i+1}',
                 x=Engine.number(origin['x'] + float(x)*spec['step_x'], 'Pattern X'),
                 y=Engine.number(origin['y'] + float(y)*spec['step_y'], 'Pattern Y'), z=origin['z'])
            for i, (x, y) in enumerate(points)]
