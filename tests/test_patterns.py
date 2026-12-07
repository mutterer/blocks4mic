import numpy as np
import pytest
from enderblocks.patterns import generate_pattern
from enderblocks.runtime import validate_expression


def spec(pattern, **kwargs):
    return dict(type='pattern', pattern=pattern, cols=3, rows=2, count=10,
                seed=1, step_x=2, step_y=-3, origin={'type': 'current_position'}, **kwargs)


@pytest.mark.parametrize('pattern,expected', [
    ('raster', [(0,0),(1,0),(2,0),(0,1),(1,1),(2,1)]),
    ('snake', [(0,0),(1,0),(2,0),(2,1),(1,1),(0,1)]),
    ('spiral', [(0,0),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1),(0,-1),(1,-1),(2,-1)])])
def test_pattern_order_and_stage_offset(pattern, expected):
    expression = spec(pattern)
    validate_expression(expression)
    result = generate_pattern(expression, dict(x=100,y=200,z=5))
    assert [(p['x'],p['y'],p['z']) for p in result] == [(100+2*x,200-3*y,5) for x,y in expected]


def test_random_matches_reference_without_changing_global_rng():
    np.random.seed(42)
    before = np.random.get_state()
    result = generate_pattern(spec('random'), dict(x=0,y=0,z=7))
    after = np.random.get_state()
    assert np.array_equal(before[1], after[1]) and before[2:] == after[2:]
    rng = np.random.RandomState(1)
    assert [p['x'] for p in result] == list(rng.uniform(0,180,10)*2)
    assert [p['y'] for p in result] == list(rng.uniform(0,180,10)*-3)


@pytest.mark.parametrize('key,value', [('pattern','bad'),('cols',0),('rows',True),('count',10001),('seed',-1),('step_x',float('inf'))])
def test_invalid_pattern(key,value):
    expression = spec('raster')
    expression[key] = value
    with pytest.raises(ValueError):
        validate_expression(expression)


def test_oversized_grid():
    expression = spec('snake')
    expression.update(cols=101,rows=100)
    with pytest.raises(ValueError, match='10000'):
        validate_expression(expression)
