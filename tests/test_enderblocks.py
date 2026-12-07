import json
from pathlib import Path
import time
import numpy as np
import pytest
import tifffile
from enderblocks.runtime import BlocksEngine, SimulatedCore, validate_program
from enderblocks.samples import OBJECT_DETECTION


class FakeMM(SimulatedCore):
    def __init__(self):
        super().__init__()
        self.x, self.y, self.z = 20., 30., 5.
        self.preset = 'Green'
        self.moves, self.channels, self.exposures = [], [], []
        self.pixels = np.zeros((64,64),dtype=np.uint16)
        self.pixels[12:20,12:20] = 2000
        self.pixels[42:50,42:50] = 2000
    def get_available_configs(self, group):
        if group != 'Channel': raise ValueError('Unknown group')
        return ['Green','Red']
    def set_config(self, group, preset):
        assert preset in self.get_available_configs(group)
        self.channels.append(preset)
        self.preset = preset
    def set_xy_position(self, x, y):
        self.moves.append(('xy',x,y))
        super().set_xy_position(x,y)
    def set_position(self, z):
        self.moves.append(('z',z))
        super().set_position(z)
    def set_exposure(self, exposure): self.exposures.append(exposure)
    def snap_image(self): pass
    def get_tagged_image(self):
        return type('Tagged',(),{'pix':self.pixels.ravel(),'tags':{'Height':64,'Width':64}})()


@pytest.fixture
def engine(tmp_path):
    engine = BlocksEngine(tmp_path)
    engine.core = FakeMM()
    yield engine
    engine.close()
    if engine.runner.thread:
        engine.runner.thread.join(3)


def acquire(save=False):
    return {'type':'acquire','id':'camera','exposure':25,'save':save}


def run(engine, program, source='snap'):
    engine.runner.start(program,source)
    engine.runner.thread.join(15)
    assert not engine.runner.thread.is_alive()
    return engine.runner.snapshot()


def test_nested_time_positions_channels_z_with_metadata(engine):
    program = [{'type':'time','count':2,'interval':0,'body':[
        {'type':'positions','positions':[{'name':'A','x':1,'y':2,'z':3},{'name':'B','x':4,'y':5,'z':6}], 'body':[
            {'type':'channels','group':'Channel','channels':['Green','Red'],'body':[
                {'type':'z','mode':'relative','start':-1,'step':1,'count':3,'body':[acquire(True)]}]}]}]}]
    status = run(engine,program)
    assert status['status'] == 'completed', status
    assert status['frames'] == 24
    assert (engine.core.x,engine.core.y,engine.core.z) == (4.,5.,8.)
    assert engine.core.preset == 'Red'
    assert engine.core.exposures == [25]*24
    files = list(engine.output_dir.glob('*.tif'))
    assert len(files) == 24
    records = []
    for path in files:
        with tifffile.TiffFile(path) as tiff:
            records.append(json.loads(tiff.pages[0].description)['experiment'])
    assert {(r['time_index'],r['position_index'],r['channel_index'],r['z_index']) for r in records} == {
        (t,p,c,z) for t in range(2) for p in range(2) for c in range(2) for z in range(3)}
    assert {r['actual_z_um'] for r in records} == {2,3,4,5,6,7,8}


def test_relative_and_absolute_stage_blocks(engine):
    program = [{'type':'move','mode':'relative','x':2,'y':-4,'z':1},
               {'type':'move','mode':'absolute','x':10,'y':20,'z':30},acquire()]
    status = run(engine,program)
    assert status['status'] == 'completed'
    assert engine.core.moves[:2] == [('xy',22.,26.),('z',6.)]
    assert (engine.core.x,engine.core.y,engine.core.z) == (10,20,30)


def test_presets_are_read_from_mm_and_invalid_presets_prevent_movement(engine):
    assert engine.channel_catalog('snap')['groups'] == {'Channel':['Green','Red']}
    program = [{'type':'move','mode':'absolute','x':0,'y':0,'z':0},
               {'type':'channels','group':'Channel','channels':['Missing'],'body':[acquire()]}]
    status = run(engine,program)
    assert status['status'] == 'error'
    assert 'presets changed' in status['error']
    assert engine.core.moves == []


def test_cancel_restores_loop_position_and_coordinates_with_reservation(engine):
    program = [{'type':'positions','positions':[{'x':1,'y':2,'z':3}],'body':[
        {'type':'time','count':100,'interval':10,'body':[acquire()]}]}]
    engine.runner.start(program,'snap')
    deadline = time.monotonic()+3
    while engine.runner.snapshot()['frames'] < 1 and time.monotonic() < deadline:
        time.sleep(.005)
    with pytest.raises(ValueError,match='experiment'):
        engine.acquisitions.start({'source':'simulate'})
    engine.runner.stop()
    engine.runner.thread.join(3)
    assert engine.runner.snapshot()['status'] == 'cancelled'
    assert (engine.core.x,engine.core.y,engine.core.z) == (20,30,5)


def test_invalid_nested_parameters_fail_before_hardware(engine):
    program = [{'type':'move','mode':'relative','x':1,'y':1,'z':1},
               {'type':'z','mode':'relative','start':0,'step':0,'count':2,'body':[acquire()]}]
    with pytest.raises(ValueError,match='nonzero'):
        engine.runner.start(program,'snap')
    assert engine.core.moves == []
    with pytest.raises(ValueError,match='million'):
        validate_program([{'type':'time','count':100000,'interval':0,'body':[
            {'type':'time','count':100000,'interval':0,'body':[acquire()]}]}])


def test_default_python_detection_outputs_count_and_pixel_positions(engine):
    status = run(engine,[acquire(),{'type':'python','code':OBJECT_DETECTION,'timeout':10}])
    assert status['status'] == 'completed',status
    output = engine.runner.output_values()
    assert output['number_of_objects'] == 2
    assert len(output['positions']) == 2
    assert output['coordinate_system'] == 'image_pixels'
    assert all(position['unit'] == 'px' for position in output['positions'])
    np.testing.assert_allclose([(p['x'],p['y']) for p in output['positions']],[(15.5,15.5),(45.5,45.5)],atol=.2)
    assert engine.preview_snapshot()[1].dtype == bool


def test_python_output_drives_position_loop_and_values_reach_next_python_block(engine):
    code = 'result = {"positions":[{"x":1,"y":2,"z":3},{"x":4,"y":5,"z":6}], "coordinate_system":"stage_um", "number_of_objects":2}'
    program = [{'type':'python','code':code,'timeout':10},
               {'type':'positions','positions_source':'python','body':[acquire()]},
               {'type':'python','code':'result = {"double_count": inputs["number_of_objects"] * 2}','timeout':10}]
    status = run(engine,program)
    assert status['status'] == 'completed',status
    assert status['frames'] == 2
    assert engine.runner.output_values() == {'double_count':4}
    assert (engine.core.x,engine.core.y,engine.core.z) == (4,5,6)


def test_pixel_positions_are_never_moved_as_stage_coordinates(engine):
    program = [acquire(),{'type':'python','code':OBJECT_DETECTION,'timeout':10},
               {'type':'positions','positions_source':'python','body':[acquire()]}]
    status = run(engine,program)
    assert status['status'] == 'error'
    assert 'not stage coordinates' in status['error']
    assert engine.core.moves == []


def test_python_timeout_and_cancel_are_reported(engine):
    with pytest.raises(ValueError, match='exceeded'):
        engine.run_script({'code':'while True: pass','timeout':.2}, None)
    engine.runner.start([{'type':'python','code':'import time; time.sleep(60)','timeout':100}],'snap')
    deadline = time.monotonic()+3
    while not engine.script_processes and time.monotonic() < deadline:
        time.sleep(.01)
    engine.runner.stop()
    engine.runner.thread.join(3)
    assert not engine.runner.thread.is_alive()
    assert engine.runner.snapshot()['status'] == 'cancelled'


def test_simulation_does_not_connect_to_real_mm(engine):
    engine.core = None
    status = run(engine,[acquire()],source='simulate')
    assert status['status'] == 'completed'
    assert engine.core is None


def literal(value):
    return {'type': 'literal', 'value': value}


def test_global_variables_and_branches(engine):
    program = [
        {'type': 'set', 'name': 'count', 'value': literal(2)},
        {'type': 'set', 'name': 'label', 'value': literal('ready')},
        {'type': 'set', 'name': 'enabled', 'value': literal(True)},
        {'type': 'if', 'condition': {'type': 'compare', 'op': 'ge',
            'left': {'type': 'get', 'name': 'count'}, 'right': literal(2)},
         'body': [{'type': 'set', 'name': 'copy', 'value': {'type': 'get', 'name': 'label'}}, acquire()],
         'otherwise': [acquire(), acquire()]},
        {'type': 'if', 'condition': literal(False), 'body': [acquire()],
         'otherwise': [{'type': 'set', 'name': 'enabled', 'value': literal(False)}]},
    ]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    assert status['frames'] == 1
    assert engine.runner.variables == {'count': 2, 'label': 'ready', 'enabled': False, 'copy': 'ready'}
    assert run(engine, [acquire()])['status'] == 'completed'
    assert engine.runner.variables == {}


@pytest.mark.parametrize('expression,message', [
    ({'type': 'get', 'name': 'missing'}, 'has not been set'),
    ({'type': 'compare', 'op': 'eq', 'left': literal(True), 'right': literal(1)}, 'same type'),
])
def test_variable_runtime_errors(engine, expression, message):
    status = run(engine, [{'type': 'set', 'name': 'value', 'value': expression}])
    assert status['status'] == 'error'
    assert message in status['error']


def test_validate_conditional_branches_before_hardware():
    with pytest.raises(ValueError, match='Exposure'):
        validate_program([{'type': 'if', 'condition': literal(True), 'body': [],
                           'otherwise': [{**acquire(), 'exposure': -1}]}])
    with pytest.raises(ValueError, match='expression'):
        validate_program([{'type': 'set', 'name': 'x', 'value': {'type': 'code'}}])


def position(x, y, z):
    return {'type': 'position', 'x': literal(x), 'y': literal(y), 'z': literal(z)}


def test_position_list_iteration_and_snapshot(engine):
    get = lambda name: {'type': 'get', 'name': name}
    program = [
        {'type': 'set', 'name': 'points', 'value': {'type': 'list', 'items': [position(1, 2, 3), position(4, 5, 6)]}},
        {'type': 'foreach', 'name': 'point', 'list': get('points'), 'body': [
            {'type': 'move_position', 'position': get('point')}, acquire(),
            {'type': 'append', 'name': 'points', 'value': get('point')},
            {'type': 'set', 'name': 'last_z', 'value': {'type': 'axis', 'axis': 'z', 'position': get('point')}},
        ]},
    ]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    assert status['frames'] == 2
    assert (engine.core.x, engine.core.y, engine.core.z) == (4, 5, 6)
    assert len(engine.runner.variables['points']) == 4
    assert engine.runner.variables['last_z'] == 6
    # Assignment and iterator values are copies, so appending does not create aliases.
    assert engine.runner.variables['point'] == {'x': 4, 'y': 5, 'z': 6}


@pytest.mark.parametrize('node,message', [
    ({'type': 'set', 'name': 'p', 'value': position(True, 0, 0)}, 'coordinates must be numbers'),
    ({'type': 'foreach', 'name': 'i', 'list': literal(5), 'body': []}, 'requires a list'),
    ({'type': 'append', 'name': 'missing', 'value': literal(1)}, 'initialized global list'),
    ({'type': 'move_position', 'position': literal(1)}, 'requires a position'),
])
def test_position_list_errors(engine, node, message):
    status = run(engine, [node])
    assert status['status'] == 'error'
    assert message in status['error']


def test_empty_list_skips_body(engine):
    status = run(engine, [{'type': 'foreach', 'name': 'i', 'list': {'type': 'list', 'items': []}, 'body': [acquire()]}])
    assert status['status'] == 'completed'
    assert status['frames'] == 0


def test_current_time_is_fresh_number_and_comparable(engine, monkeypatch):
    readings = iter([1800000000.25, 1800000001.5])
    monkeypatch.setattr('enderblocks.runtime.time', lambda: next(readings))
    now = {'type': 'current_time'}
    program = [
        {'type': 'set', 'name': 'started', 'value': now},
        {'type': 'if', 'condition': {'type': 'compare', 'op': 'gt',
            'left': now, 'right': {'type': 'get', 'name': 'started'}},
         'body': [{'type': 'set', 'name': 'later', 'value': literal(True)}],
         'otherwise': [{'type': 'set', 'name': 'later', 'value': literal(False)}]},
    ]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    assert engine.runner.variables == {'started': 1800000000.25, 'later': True}


def test_forever_stop_restores_nested_stages_and_skips_following_blocks(engine):
    program = [{'type': 'forever', 'body': [
        {'type': 'z', 'count': 2, 'start': 1, 'step': 1, 'mode': 'relative', 'body': [
            acquire(), {'type': 'if', 'condition': literal(True),
                        'body': [{'type': 'stop'}], 'otherwise': []}, acquire()]},
        acquire()]}, acquire()]
    status = run(engine, program)
    assert status['status'] == 'cancelled', status
    assert status['frames'] == 1
    assert engine.core.z == 5
    assert engine.runner.forever_depth == 0
    assert run(engine, [acquire()])['status'] == 'completed'


def test_forever_repeats_until_external_stop(engine):
    engine.runner.start([{'type': 'forever', 'body': [
        {'type': 'set', 'name': 'now', 'value': {'type': 'current_time'}}]}], 'simulate')
    deadline = time.monotonic() + 3
    while engine.runner.actions < 5 and time.monotonic() < deadline:
        time.sleep(.005)
    assert engine.runner.actions >= 5
    engine.runner.stop()
    engine.runner.thread.join(3)
    assert engine.runner.snapshot()['status'] == 'cancelled'
    assert not engine.runner.snapshot()['running']


def test_empty_forever_is_rejected():
    with pytest.raises(ValueError, match='Forever loop has no blocks'):
        validate_program([{'type': 'forever', 'body': []}])


def test_python_positions_to_global_list_then_iterate(engine):
    program = [acquire(), {'type': 'python', 'timeout': 10, 'code': '''
result = {"coordinate_system": "stage_um", "positions": [
    {"x": 1, "y": 2, "z": 3}, {"x": 4, "y": 5, "z": 6}]}
'''}, {'type': 'set', 'name': 'targets', 'value': {'type': 'python_result', 'key': 'positions'}},
        {'type': 'foreach', 'name': 'target', 'list': {'type': 'get', 'name': 'targets'}, 'body': [
            {'type': 'move_position', 'position': {'type': 'get', 'name': 'target'}}, acquire()]}]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    assert status['frames'] == 3
    assert (engine.core.x, engine.core.y, engine.core.z) == (4, 5, 6)
    assert len(engine.runner.variables['targets']) == 2
    assert engine.runner.variables['targets'][0]['x'] == 1


@pytest.mark.parametrize('outputs,message', [
    (None, 'containing a positions list'),
    ({'positions': [{'x': 1, 'y': 2, 'z': 3}]}, 'not stage coordinates'),
    ({'coordinate_system': 'stage_um', 'positions': [{'x': True, 'y': 2, 'z': 3}]}, 'not booleans'),
    ({'coordinate_system': 'stage_um', 'positions': [{'x': 1, 'y': 2}]}, 'Python stage z'),
])
def test_python_positions_value_validates_outputs(engine, outputs, message):
    engine.runner.outputs = outputs
    with pytest.raises(ValueError, match=message):
        engine.runner.evaluate({'type': 'python_positions'})


def test_python_positions_value_empty_and_copy(engine):
    engine.runner.outputs = {'coordinate_system': 'stage_um', 'positions': []}
    assert engine.runner.evaluate({'type': 'python_positions'}) == []
    engine.runner.outputs['positions'] = [{'x': 1, 'y': 2, 'z': 3, 'unit': 'um'}]
    values = engine.runner.evaluate({'type': 'python_positions'})
    values[0]['x'] = 99
    assert engine.runner.outputs['positions'][0]['x'] == 1


@pytest.mark.parametrize('key,value', [('number_of_objects', 3), ('label', 'objects'), ('found', True), ('scores', [1, 2.5])])
def test_get_python_result_key(engine, key, value):
    engine.runner.outputs = {key: value}
    expr = {'type': 'python_result', 'key': key}
    validate_program([{'type': 'set', 'name': 'value', 'value': expr}])
    assert engine.runner.evaluate(expr) == value


def test_get_python_result_missing_and_unsupported(engine):
    with pytest.raises(ValueError, match='Run Python processing first'):
        engine.runner.evaluate({'type': 'python_result', 'key': 'missing'})
    engine.runner.outputs = {'other': None}
    with pytest.raises(ValueError, match='has no key'):
        engine.runner.evaluate({'type': 'python_result', 'key': 'missing'})
    with pytest.raises(ValueError, match='result values must be'):
        engine.runner.evaluate({'type': 'python_result', 'key': 'other'})


def test_get_python_result_positions_and_copy(engine):
    engine.runner.outputs = {'coordinate_system': 'stage_um', 'positions': [{'x': 1, 'y': 2, 'z': 3}]}
    expr = {'type': 'python_result', 'key': 'positions'}
    values = engine.runner.evaluate(expr)
    values[0]['x'] = 99
    assert engine.runner.outputs['positions'][0]['x'] == 1
    engine.runner.outputs['coordinate_system'] = 'image_pixels'
    with pytest.raises(ValueError, match='not stage coordinates'):
        engine.runner.evaluate(expr)


def test_alert_emits_message_and_continues(engine):
    messages = []
    engine.runner.on_alert = messages.append
    status = run(engine, [
        {'type': 'alert', 'message': literal('Objects found')},
        {'type': 'alert', 'message': literal(3)}, acquire()])
    assert status['status'] == 'completed', status
    assert messages == [{'message': 'Objects found', 'delay': 1, 'color': '#ffffff'},
                        {'message': '3', 'delay': 1, 'color': '#ffffff'}]
    assert status['frames'] == 1


def test_positions_table_add_read_clear_and_loop(engine):
    changes = []
    engine.runner.on_positions_table = changes.append
    program = [
        {'type': 'table_add', 'value': position(1, 2, 3), 'clear': False},
        {'type': 'table_add', 'value': {'type': 'list', 'items': [position(4, 5, 6)]}, 'clear': False},
        {'type': 'set', 'name': 'saved', 'value': {'type': 'table_positions'}},
        {'type': 'table_add', 'value': position(7, 8, 9), 'clear': True},
        {'type': 'positions', 'positions_source': 'table', 'body': [acquire()]},
    ]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    assert status['frames'] == 1
    assert [p['x'] for p in engine.runner.variables['saved']] == [1, 4]
    assert [len(rows) for rows in changes] == [1, 2, 1]
    assert engine.runner.positions_table[0]['x'] == 7
    assert engine.core.z == 9  # Successful loops retain their final position.


def test_positions_table_initial_state_and_empty_clear(engine):
    engine.runner.start([
        {'type': 'set', 'name': 'before', 'value': {'type': 'table_positions'}},
        {'type': 'table_add', 'value': {'type': 'list', 'items': []}, 'clear': True},
    ], 'simulate', [{'name': 'Initial', 'x': 10, 'y': 20, 'z': 30}])
    engine.runner.thread.join(3)
    assert engine.runner.variables['before'][0]['name'] == 'Initial'
    assert engine.runner.positions_table == []


def test_positions_table_rejects_invalid_list_atomically(engine):
    status = run(engine, [
        {'type': 'table_add', 'value': position(1, 2, 3), 'clear': False},
        {'type': 'table_add', 'value': {'type': 'list', 'items': [position(4, 5, 6), literal('bad')]}, 'clear': True},
    ])
    assert status['status'] == 'error'
    assert [p['x'] for p in engine.runner.positions_table] == [1]


def test_micro_manager_calibration_converts_using_detection_frame(engine):
    engine.core.pixel_size_um = .125 ** .5
    engine.core.pixel_size_affine = [0, -.5, 123, .25, 0, -456]
    status = run(engine, [acquire(), {'type': 'python', 'timeout': 10, 'code': '''
result = {"coordinate_system": "image_pixels", "positions": [
    {"x": 31.5, "y": 31.5}, {"x": 35.5, "y": 33.5}]}
'''}])
    assert status['status'] == 'completed', status
    # An objective/calibration change, movement and a new preview must not
    # reinterpret detections from the older acquired frame.
    engine.core.pixel_size_um = 2
    engine.core.pixel_size_affine = [2, 0, 0, 0, 2, 0]
    engine.core.x, engine.core.y, engine.core.z = 500, 600, 700
    engine.execute('snap', {}, None)
    targets = engine.runner.python_positions()
    assert (targets[0]['x'], targets[0]['y'], targets[0]['z']) == (20, 30, 5)
    assert (targets[1]['x'], targets[1]['y'], targets[1]['z']) == (19, 31, 5)


def test_legacy_calibration_override_is_rejected():
    with pytest.raises(ValueError, match='no longer supported'):
        validate_program([{'type': 'calibration', 'xx': 1, 'xy': 0, 'yx': 0, 'yy': 1}])


def test_alert_text_delay_and_color(engine):
    alerts = []
    engine.runner.on_alert = alerts.append
    status = run(engine, [{'type': 'alert', 'message': literal(3), 'text': 'objects found', 'delay': 2.5, 'color': '#224466'}])
    assert status['status'] == 'completed'
    assert alerts == [{'message': '3 objects found', 'delay': 2.5, 'color': '#224466'}]


@pytest.mark.parametrize('options', [{'delay': -1}, {'delay': True}, {'color': 'red'}, {'text': 3}])
def test_invalid_alert_options(options):
    with pytest.raises(ValueError):
        validate_program([{'type': 'alert', 'message': literal('hello'), **options}])


@pytest.mark.parametrize('op,left,right,expected', [
    ('add', 2, 3, 5), ('subtract', 10, 3, 7), ('multiply', 3, 4, 12),
    ('divide', 5, 2, 2.5), ('modulo', 7, 3, 1), ('power', 2, 3, 8),
])
def test_number_operators(engine, op, left, right, expected):
    expr = {'type': 'arithmetic', 'op': op, 'left': literal(left), 'right': literal(right)}
    validate_program([{'type': 'set', 'name': 'n', 'value': expr}])
    assert engine.runner.evaluate(expr) == expected


@pytest.mark.parametrize('op,left,right,expected', [
    (op, left, right, (left and right) if op == 'and' else (left or right) if op == 'or' else left != right)
    for op in ('and', 'or', 'xor') for left in (False, True) for right in (False, True)
])
def test_boolean_operators(engine, op, left, right, expected):
    expr = {'type': 'logic', 'op': op, 'left': literal(left), 'right': literal(right)}
    validate_program([{'type': 'set', 'name': 'b', 'value': expr}])
    assert engine.runner.evaluate(expr) is expected
    assert engine.runner.evaluate({'type': 'not', 'value': expr}) is (not expected)


@pytest.mark.parametrize('op,left', [('and', False), ('or', True)])
def test_logic_short_circuits(engine, op, left):
    assert engine.runner.evaluate({'type': 'logic', 'op': op, 'left': literal(left),
                                   'right': {'type': 'get', 'name': 'unset'}}) is left


@pytest.mark.parametrize('expr', [
    {'type': 'arithmetic', 'op': 'divide', 'left': literal(1), 'right': literal(0)},
    {'type': 'arithmetic', 'op': 'add', 'left': literal(True), 'right': literal(1)},
    {'type': 'arithmetic', 'op': 'power', 'left': literal(-1), 'right': literal(.5)},
    {'type': 'arithmetic', 'op': 'power', 'left': literal(1e100), 'right': literal(100)},
    {'type': 'not', 'value': literal(1)},
    {'type': 'logic', 'op': 'and', 'left': literal(True), 'right': literal(1)},
])
def test_operator_errors(engine, expr):
    with pytest.raises(ValueError):
        engine.runner.evaluate(expr)


def test_current_position_reads_fresh_stage_coordinates(engine):
    current = {'type': 'current_position'}
    status = run(engine, [
        {'type': 'set', 'name': 'before', 'value': current},
        {'type': 'move', 'mode': 'absolute', 'x': 1, 'y': 2, 'z': 3},
        {'type': 'table_add', 'value': current, 'clear': True},
        {'type': 'set', 'name': 'z', 'value': {'type': 'axis', 'axis': 'z', 'position': current}},
        {'type': 'move_position', 'position': {'type': 'get', 'name': 'before'}},
    ])
    assert status['status'] == 'completed', status
    assert engine.runner.variables['before'] == {'x': 20, 'y': 30, 'z': 5}
    assert engine.runner.variables['z'] == 3
    assert engine.runner.positions_table[0]['x'] == 1
    assert (engine.core.x, engine.core.y, engine.core.z) == (20, 30, 5)


def test_activate_channel_and_objective_presets(engine):
    core = engine.core
    configurations = {'Channel': ['Green', 'Red'], 'Objective': ['10x', '40x'], 'Other': ['Test']}
    active = {'Channel': 'Green', 'Objective': '10x', 'Other': 'Test'}
    applied = []
    core.get_available_config_groups = lambda: list(configurations)
    core.get_available_configs = lambda group: configurations[group]
    core.get_current_config = lambda group: active[group]
    def apply(group, preset):
        applied.append((group, preset))
        active[group] = preset
    core.set_config = apply
    result = engine.activate_preset('snap', 'Objective', '40x')
    assert result['active']['Objective'] == '40x'
    result = engine.activate_preset('snap', 'Channel', 'Red')
    assert result['active']['Channel'] == 'Red'
    assert applied == [('Objective', '40x'), ('Channel', 'Red')]
    with pytest.raises(ValueError, match='Only Channel and Objective'):
        engine.activate_preset('snap', 'Other', 'Test')
    with pytest.raises(ValueError, match='Unknown preset'):
        engine.activate_preset('snap', 'Channel', 'missing')


def test_activate_preset_rejected_during_experiment(engine):
    engine.runner.start([{'type': 'forever', 'body': [{'type': 'set', 'name': 'n', 'value': literal(1)}]}], 'simulate')
    try:
        with pytest.raises(ValueError, match='Stop the experiment'):
            engine.activate_preset('simulate', 'Channel', 'FITC')
    finally:
        engine.runner.stop()
        engine.runner.thread.join(3)


def test_position_loop_from_variable_snapshots_list_and_retains_final_stage(engine):
    status = run(engine, [
        {'type': 'set', 'name': 'targets', 'value': {'type': 'list', 'items': [position(1,2,3), position(4,5,6)]}},
        {'type': 'positions', 'positions_source': 'variable', 'list': {'type': 'get', 'name': 'targets'},
         'body': [acquire(), {'type': 'append', 'name': 'targets', 'value': position(7,8,9)}]}])
    assert status['status'] == 'completed', status
    assert status['frames'] == 2
    assert len(engine.runner.variables['targets']) == 4
    assert (engine.core.x, engine.core.y, engine.core.z) == (4,5,6)


def test_position_loop_validates_whole_variable_before_moving(engine):
    status = run(engine, [
        {'type': 'set', 'name': 'targets', 'value': {'type': 'list', 'items': [position(1,2,3), literal('bad')]}},
        {'type': 'positions', 'positions_source': 'variable', 'list': {'type': 'get', 'name': 'targets'}, 'body': [acquire()]}])
    assert status['status'] == 'error'
    assert not engine.core.moves


def test_position_loop_variable_requires_connected_expression():
    with pytest.raises(ValueError, match='Invalid expression'):
        validate_program([{'type': 'positions', 'positions_source': 'variable', 'body': [acquire()]}])


def test_change_channel_and_objective_blocks(engine):
    core = engine.core
    groups = {'Channel': ['Green','Red'], 'Objective': ['10x','40x']}
    applied = []
    core.get_available_config_groups = lambda: list(groups)
    core.get_available_configs = lambda group: groups[group]
    core.set_config = lambda group, preset: applied.append(('set',group,preset))
    core.wait_for_config = lambda group, preset: applied.append(('wait',group,preset))
    status = run(engine, [
        {'type': 'preset', 'role': 'objective', 'group': 'Objective', 'preset': '40x'},
        {'type': 'preset', 'role': 'channel', 'group': 'Channel', 'preset': 'Red'}, acquire()])
    assert status['status'] == 'completed', status
    assert applied == [('set','Objective','40x'),('wait','Objective','40x'),('set','Channel','Red'),('wait','Channel','Red')]
    assert status['frames'] == 1


def test_preset_preflight_rejects_stale_choice_before_movement(engine):
    status = run(engine, [
        {'type': 'move', 'mode': 'absolute', 'x': 1, 'y': 2, 'z': 3},
        {'type': 'preset', 'role': 'channel', 'group': 'Channel', 'preset': 'Missing'}])
    assert status['status'] == 'error'
    assert 'read presets again' in status['error']
    assert engine.core.moves == []


def configure_property_core(core):
    properties = {'Camera': ['Gain', 'Mode', 'Serial', 'InitOnly'], 'Lamp': ['Label']}
    core.get_loaded_devices = lambda: list(properties)
    core.get_device_property_names = lambda device: properties[device]
    core.is_property_read_only = lambda device, prop: prop == 'Serial'
    core.is_property_pre_init = lambda device, prop: prop == 'InitOnly'
    core.get_allowed_property_values = lambda device, prop: ['Mono', 'RGB'] if prop == 'Mode' else []
    core.has_property_limits = lambda device, prop: prop == 'Gain'
    core.get_property_lower_limit = lambda device, prop: 0
    core.get_property_upper_limit = lambda device, prop: 10


def test_device_catalog_and_property_setting(engine):
    configure_property_core(engine.core)
    assert engine.device_catalog('snap')['devices'] == {'Camera': ['Gain','Mode'], 'Lamp': ['Label']}
    changes = []
    engine.core.set_property = lambda *args: changes.append(('set', *args))
    engine.core.wait_for_device = lambda device: changes.append(('wait', device))
    status = run(engine, [
        {'type': 'property', 'device': 'Camera', 'property': 'Gain', 'value': '2.5'},
        {'type': 'property', 'device': 'Lamp', 'property': 'Label', 'value': ''},
    ])
    assert status['status'] == 'completed', status
    assert changes == [('set','Camera','Gain','2.5'),('wait','Camera'),('set','Lamp','Label',''),('wait','Lamp')]


@pytest.mark.parametrize('device,prop,value', [
    ('Missing','Gain','1'), ('Camera','Missing','1'), ('Camera','Serial','1'),
    ('Camera','InitOnly','1'), ('Camera','Gain','20'), ('Camera','Mode','invalid')])
def test_device_property_preflight_before_other_actions(engine, device, prop, value):
    configure_property_core(engine.core)
    status = run(engine, [
        {'type': 'move', 'mode': 'absolute', 'x': 1, 'y': 2, 'z': 3},
        {'type': 'property', 'device': device, 'property': prop, 'value': value}])
    assert status['status'] == 'error'
    assert engine.core.moves == []


def test_working_directory_routes_capture_tiffs_and_resets_each_run(engine, tmp_path):
    destination = tmp_path / 'chosen images'
    destination.mkdir()
    default = engine.output_dir
    status = run(engine, [
        {'type': 'working_directory', 'directory': str(destination)},
        {'type': 'time', 'count': 2, 'interval': 0, 'body': [acquire(True)]}])
    assert status['status'] == 'completed', status
    assert len(list(destination.glob('t000_*.tif'))) == 1
    assert len(list(destination.glob('t001_*.tif'))) == 1
    assert not list(default.glob('*.tif'))
    assert engine.output_dir == default
    assert Path(status['saved_path']).parent == destination
    status = run(engine, [acquire(True)])
    assert status['status'] == 'completed'
    assert Path(status['saved_path']).parent == default


def test_empty_working_directory_reverts_to_default(engine, tmp_path):
    destination = tmp_path / 'chosen'
    destination.mkdir()
    status = run(engine, [
        {'type': 'working_directory', 'directory': str(destination)},
        {'type': 'working_directory', 'directory': ''}, acquire(True)])
    assert status['status'] == 'completed', status
    assert not list(destination.glob('*.tif'))
    assert len(list(engine.output_dir.glob('*.tif'))) == 1


def test_invalid_working_directory_rejected_before_hardware(engine, tmp_path):
    for directory in (str(tmp_path / 'missing'), 42):
        with pytest.raises(ValueError, match='Working directory'):
            engine.runner.start([{'type': 'working_directory', 'directory': directory}, acquire()], 'snap')
    assert engine.core.exposures == []


def test_working_directory_does_not_enable_saving(engine, tmp_path):
    destination = tmp_path / 'chosen'
    destination.mkdir()
    status = run(engine, [{'type': 'working_directory', 'directory': str(destination)}, acquire(False)])
    assert status['status'] == 'completed'
    assert not list(destination.iterdir())


def test_first_live_frame_matches_successful_acquisition_state(engine):
    captured = []
    engine.core.snap_image = lambda: captured.append(
        (engine.core.x, engine.core.y, engine.core.z, engine.core.preset))
    status = run(engine, [{'type':'positions', 'positions':[{'x':1,'y':2,'z':3}],
        'body':[{'type':'channels','group':'Channel','channels':['Green','Red'],
            'body':[{'type':'z','mode':'absolute','start':10,'step':1,'count':2,
                     'body':[acquire()]}]}]}])
    assert status['status'] == 'completed', status
    last = captured[-1]
    assert last == (1,2,11,'Red')
    moves = list(engine.core.moves)
    job = engine.acquisitions.start({'source':'snap','frames':1,'save':False,'exposure':25})
    deadline = time.monotonic() + 3
    while engine.acquisitions.active and time.monotonic() < deadline:
        time.sleep(.01)
    assert engine.acquisitions.next(job['job_id'])['kind'] == 'frame'
    assert captured[-1] == last
    assert engine.core.moves == moves


def test_acquire_current_exposure_never_sets_camera_exposure(engine):
    engine.core.get_exposure = lambda: 37.5
    status = run(engine, [{'type':'acquire','save':True}])
    assert status['status'] == 'completed', status
    assert status['frames'] == 1
    assert engine.core.exposures == []
    metadata = engine.preview_snapshot()[2]
    assert metadata['exposure_ms'] == 37.5
    assert len(list(engine.output_dir.glob('*.tif'))) == 1


def test_simulator_current_exposure_uses_previous_acquisition(engine):
    status = run(engine, [{'type':'acquire','exposure':17,'save':False},
                          {'type':'acquire','save':False}], source='simulate')
    assert status['status'] == 'completed', status
    assert engine.preview_snapshot()[2]['exposure_ms'] == 17


def test_processing_blocks_force_internal_sixty_second_timeout(engine, monkeypatch):
    seen = []
    def python(params, payload):
        seen.append(('python', params['timeout']))
        return {'result':{}}
    def fiji(owner, params, payload, cancel):
        seen.append(('fiji', params['timeout']))
        return {'result':{}}
    monkeypatch.setattr(engine, 'run_script', python)
    monkeypatch.setattr('enderblocks.runtime.run_fiji', fiji)
    status = run(engine,[{'type':'python','code':'result={}','timeout':.2},
                         {'type':'fiji','code':'results="{}";','timeout':999}])
    assert status['status']=='completed', status
    assert seen == [('python',60),('fiji',60)]
