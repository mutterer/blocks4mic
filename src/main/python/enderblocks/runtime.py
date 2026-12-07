"""Validated structured microscopy programs, executed sequentially in Python."""
from copy import deepcopy
from pathlib import Path
from .patterns import generate_pattern, validate_pattern
from threading import Event, Thread
from time import monotonic, time
from uuid import uuid4
import math

from enderblocks.engine import Engine
from enderblocks.acquisition import Acquisitions
from .nd import build as build_nd
from .navigation import StageNavigation
from .fiji import run_fiji, show_in_fiji
from .acquisition_metadata import hardware_metadata, frame_metadata, complete_record
from .calibration import frame_calibration


SIM_CHANNELS = {'Channel': ['DAPI', 'FITC']}


class Cancelled(Exception):
    pass


class SimulatedCore:
    """Stage/channel state for explicitly labelled simulation mode."""
    def __init__(self):
        self.x, self.y, self.z = 0., 0., 0.
        self.preset = 'DAPI'
        self.pixel_size_um = 0.
        self.pixel_size_affine = [0.] * 6
        self.exposure_ms = 50.
    def get_exposure(self): return self.exposure_ms
    def get_xy_stage_device(self): return 'Simulated XY'
    def get_focus_device(self): return 'Simulated Z'
    def get_x_position(self): return self.x
    def get_y_position(self): return self.y
    def get_position(self): return self.z
    def set_xy_position(self, x, y): self.x, self.y = x, y
    def set_position(self, z): self.z = z
    def wait_for_device(self, device): pass
    def get_available_config_groups(self): return list(SIM_CHANNELS)
    def get_available_configs(self, group): return SIM_CHANNELS[group]
    def get_current_config(self, group): return self.preset
    def get_channel_group(self): return 'Channel'
    def set_config(self, group, preset): self.preset = preset
    def wait_for_config(self, group, preset): pass
    def get_pixel_size_um(self): return self.pixel_size_um
    def get_pixel_size_affine(self): return list(self.pixel_size_affine)


def names(value):
    try:
        return [str(item) for item in value]
    except TypeError:
        return [str(value.get(i)) for i in range(value.size())]


def variable_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ValueError('Global variable names must contain 1 to 200 characters')
    return name


def validate_expression(expr, depth=0):
    if not isinstance(expr, dict) or depth > 20:
        raise ValueError('Invalid expression or nesting exceeds 20 levels')
    kind = expr.get('type')
    if kind == 'python_result':
        if not isinstance(expr.get('key'), str) or not expr['key'] or len(expr['key']) > 200:
            raise ValueError('Result key must contain 1 to 200 characters')
        return
    if kind in ('current_time', 'current_image', 'python_positions', 'table_positions', 'current_position'):
        return
    if kind == 'literal':
        value = expr.get('value')
        if type(value) not in (int, float, str, bool):
            raise ValueError('Values must be numbers, strings or booleans')
        if type(value) in (int, float):
            Engine.number(value, 'Variable value')
    elif kind == 'pattern':
        validate_pattern(expr)
        validate_expression(expr.get('origin'), depth+1)
    elif kind == 'position':
        for axis in ('x', 'y', 'z'):
            validate_expression(expr.get(axis), depth+1)
    elif kind == 'axis':
        if expr.get('axis') not in ('x', 'y', 'z'):
            raise ValueError('Unknown position axis')
        validate_expression(expr.get('position'), depth+1)
    elif kind == 'list':
        if not isinstance(expr.get('items'), list) or len(expr['items']) > 10000:
            raise ValueError('Lists must contain at most 10000 items')
        for item in expr['items']:
            validate_expression(item, depth+1)
    elif kind == 'get':
        variable_name(expr.get('name'))
    elif kind == 'not':
        validate_expression(expr.get('value'), depth+1)
    elif kind in ('arithmetic', 'logic'):
        allowed = ('add', 'subtract', 'multiply', 'divide', 'modulo', 'power') if kind == 'arithmetic' else ('and', 'or', 'xor')
        if expr.get('op') not in allowed:
            raise ValueError('Unknown operator')
        validate_expression(expr.get('left'), depth+1)
        validate_expression(expr.get('right'), depth+1)
    elif kind == 'compare':
        if expr.get('op') not in ('eq', 'ne', 'lt', 'le', 'gt', 'ge'):
            raise ValueError('Unknown comparison operator')
        validate_expression(expr.get('left'), depth+1)
        validate_expression(expr.get('right'), depth+1)
    else:
        raise ValueError('Unknown expression type')


def value_type(value):
    if isinstance(value, dict) and 'image_id' in value: return 'image'
    if isinstance(value, dict): return 'position'
    if isinstance(value, list): return 'list'
    return 'boolean' if isinstance(value, bool) else 'string' if isinstance(value, str) else 'number'


def working_directory_path(value):
    if not isinstance(value, str):
        raise ValueError('Working directory must be a folder path')
    if not value.strip():
        return None
    directory = Path(value).expanduser().resolve()
    if not directory.is_dir():
        raise ValueError(f'Working directory does not exist or is not a folder: {directory}')
    return directory


def validate_program(program):
    """Validate the entire plan, including nested moves, before touching hardware."""
    if not isinstance(program, list) or not program:
        raise ValueError('Connect at least one block below the experiment block')
    blocks, estimated = 0, 0
    def number(value, label):
        if isinstance(value, bool):
            raise ValueError(f'{label} must be a number')
        return Engine.number(value, label)
    def integer(value, label, maximum):
        numeric = number(value, label)
        if int(numeric) != numeric or not 1 <= numeric <= maximum:
            raise ValueError(f'{label} must be an integer from 1 to {maximum}')
        return int(numeric)
    def visit(items, depth, multiplier):
        nonlocal blocks, estimated
        if not isinstance(items, list) or depth > 20:
            raise ValueError('Invalid program body or nesting exceeds 20 loops')
        for node in items:
            blocks += 1
            if blocks > 1000 or not isinstance(node, dict):
                raise ValueError('Invalid program or more than 1000 blocks')
            kind = node.get('type')
            if kind in ('set', 'append'):
                variable_name(node.get('name'))
                validate_expression(node.get('value'))
                count = 1
            elif kind == 'working_directory':
                working_directory_path(node.get('directory', ''))
                count = 1
            elif kind == 'show_fiji':
                validate_expression(node.get('image'))
                if not isinstance(node.get('title', ''), str) or len(node.get('title', '')) > 200:
                    raise ValueError('Fiji image title must contain at most 200 characters')
                count = 1
            elif kind == 'calibration':
                raise ValueError('Calibration blocks are no longer supported. Configure Pixel Size Calibration in Micro-Manager.')
            elif kind == 'table_add':
                validate_expression(node.get('value'))
                if not isinstance(node.get('clear'), bool):
                    raise ValueError('Clear positions table must be a boolean')
                count = 1
            elif kind == 'alert':
                validate_expression(node.get('message'))
                if not isinstance(node.get('text', ''), str):
                    raise ValueError('Alert text must be a string')
                if not 0 <= number(node.get('delay', 1), 'Alert fade delay') <= 86400:
                    raise ValueError('Alert fade delay must be between 0 and 86400 seconds')
                color = node.get('color', '#ffffff')
                if not isinstance(color, str) or len(color) != 7 or color[0] != '#' or any(c not in '0123456789abcdefABCDEF' for c in color[1:]):
                    raise ValueError('Alert background color must be a hex color such as #ffffff')
                count = 1
            elif kind == 'stop':
                count = 1
            elif kind == 'forever':
                if not node.get('body'):
                    raise ValueError('Forever loop has no blocks inside it')
                visit(node['body'], depth+1, multiplier)
                count = 1
            elif kind == 'foreach':
                variable_name(node.get('name'))
                validate_expression(node.get('list'))
                visit(node.get('body'), depth+1, multiplier)
                count = 1
            elif kind == 'move_position':
                validate_expression(node.get('position'))
                count = 1
            elif kind == 'if':
                validate_expression(node.get('condition'))
                visit(node.get('body'), depth+1, multiplier)
                visit(node.get('otherwise'), depth+1, multiplier)
                count = 1
            elif kind == 'time':
                count = integer(node.get('count'), 'Time points', 100000)
                if not 0 <= number(node.get('interval'), 'Time interval') <= 86400:
                    raise ValueError('Time interval must be between 0 and 86400 seconds')
            elif kind == 'z':
                count = integer(node.get('count'), 'Z planes', 10000)
                number(node.get('start'), 'Z start')
                step = number(node.get('step'), 'Z step')
                if count > 1 and step == 0:
                    raise ValueError('Z step must be nonzero for multiple planes')
                if node.get('mode') not in ('relative', 'absolute'):
                    raise ValueError('Z mode must be relative or absolute')
                number(float(node['start'])+(count-1)*step, 'Last Z position')
            elif kind == 'property':
                if any(not isinstance(node.get(key), str) or not node[key] for key in ('device', 'property')):
                    raise ValueError('Choose a device and property')
                if not isinstance(node.get('value'), str):
                    raise ValueError('Device property value must be text')
                count = 1
            elif kind == 'preset':
                if node.get('role') not in ('channel', 'objective'):
                    raise ValueError('Preset role must be channel or objective')
                if any(not isinstance(node.get(key), str) or not node[key] for key in ('group', 'preset')):
                    raise ValueError('Choose a configuration group and preset')
                count = 1
            elif kind == 'channels':
                selected = node.get('channels')
                if not isinstance(node.get('group'), str) or not node['group']:
                    raise ValueError('Read Micro-Manager presets and choose a channel group')
                if not isinstance(selected, list) or not selected or len(selected) > 1000:
                    raise ValueError('Select at least one channel preset')
                if any(not isinstance(preset, str) or not preset for preset in selected) or len(set(selected)) != len(selected):
                    raise ValueError('Channel presets must be unique names')
                count = len(selected)
            elif kind == 'positions':
                positions = node.get('positions')
                if node.get('positions_source', 'saved') in ('python', 'table', 'variable'):
                    if node['positions_source'] == 'variable':
                        validate_expression(node.get('list'))
                    if not node.get('body'):
                        raise ValueError('positions loop has no blocks inside it')
                    estimated += multiplier
                    if estimated > 1000000:
                        raise ValueError('Program exceeds one million actions')
                    visit(node.get('body'), depth+1, multiplier)
                    continue
                if node.get('positions_source', 'saved') != 'saved':
                    raise ValueError('Unknown positions source')
                if not isinstance(positions, list) or not positions or len(positions) > 10000:
                    raise ValueError('Add at least one XYZ position')
                for pos in positions:
                    if not isinstance(pos, dict):
                        raise ValueError('Invalid XYZ position')
                    for axis in ('x', 'y', 'z'):
                        number(pos.get(axis), f'Position {axis}')
                count = len(positions)
            elif kind == 'move':
                if node.get('mode') not in ('relative', 'absolute'):
                    raise ValueError('Stage mode must be relative or absolute')
                for axis in ('x', 'y', 'z'):
                    number(node.get(axis), axis)
                count = 1
            elif kind in ('python', 'fiji'):
                label = 'Fiji' if kind == 'fiji' else 'Python'
                if not isinstance(node.get('code'), str) or not node['code'].strip():
                    raise ValueError(f'Enter code in the {label} image-processing block')
                if len(node['code']) > 100000:
                    raise ValueError(f'{label} code exceeds 100 KB')
                count = 1
            elif kind == 'nd_builder':
                if node.get('axis') not in ('C', 'Z', 'T'):
                    raise ValueError('nD builder axis must be C, Z, or T')
                count = 1
            elif kind == 'acquire':
                if 'exposure' in node and not .001 <= number(node['exposure'], 'Exposure') <= 60000:
                    raise ValueError('Exposure must be between 0.001 and 60000 ms')
                if not isinstance(node.get('save'), bool):
                    raise ValueError('Save images must be a boolean')
                count = 1
            else:
                raise ValueError(f'Unknown block type: {kind}')
            estimated += multiplier*count
            if estimated > 1000000:
                raise ValueError('Program exceeds one million actions; reduce loop counts')
            if kind in ('time', 'z', 'channels', 'positions'):
                if not node.get('body'):
                    raise ValueError(f'{kind} loop has no blocks inside it')
                visit(node['body'], depth+1, multiplier*count)
    visit(program, 0, 1)
    return deepcopy(program)


class CoordinatedAcquisitions(Acquisitions):
    def start(self, params):
        with self.lock:
            if self.engine.runner.snapshot()['running']:
                raise ValueError('An experiment is running. Stop it before starting live view.')
            return super().start(params)

    def status(self):
        with self.lock:
            status = self.engine.runner.snapshot()
            if status['running']:
                return {'status': status['status'], 'frames': status['frames'], 'error': status['error']}
            return super().status()

    def stop(self, key=None):
        self.engine.navigation.stop()
        with self.lock:
            if self.engine.runner.snapshot()['running'] and key is None:
                return self.engine.runner.stop()
            return super().stop(key)


class BlocksEngine(Engine):
    def __init__(self, output_dir):
        super().__init__(output_dir)
        self.simulation = SimulatedCore()
        # Explicit simulator scale, never used for physical hardware.
        self.simulation.pixel_size_um = 1.
        self.simulation.pixel_size_affine = [1., 0., 0., 0., 1., 0.]
        self.acquisitions = CoordinatedAcquisitions(self)
        self.runner = Runner(self)
        self.navigation = StageNavigation(self)

    def _execute(self, operation, params, payload):
        if operation == 'simulate':
            if params.get('use_current_exposure'):
                params = {**params, 'exposure': self.simulation.get_exposure()}
            else:
                self.simulation.exposure_ms = float(params.get('exposure', 50))
        if operation == 'save':
            params = {**params, 'timestamp_filename': True}
            with self.image_lock:
                entry = self.images.get((payload or {}).get('image_id'))
            if entry is not None:
                image, metadata = entry
                metadata = dict(metadata)
                if 'hardware_snapshot_at_utc' not in metadata:
                    source = {'simulation': 'simulate', 'Micro-Manager': 'snap'}.get(metadata.get('source'))
                    if source is not None:
                        try:
                            metadata.update(hardware_metadata(self.core_for(source)))
                        except Exception as exc:
                            metadata.setdefault('metadata_read_errors', []).append(
                                {'field': 'hardware_snapshot', 'error': str(exc)})
                        metadata['hardware_snapshot_phase'] = 'save'
                metadata = complete_record(metadata)
                with self.image_lock:
                    self.images[payload['image_id']] = (image, metadata)
                payload = {**payload, 'metadata': metadata}
        result = super()._execute(operation, params, payload)
        if operation in ('snap', 'simulate'):
            core = self.core_for(operation)
            stage = {}
            if core.get_xy_stage_device():
                stage.update(x_um=float(core.get_x_position()), y_um=float(core.get_y_position()))
            if core.get_focus_device():
                stage['z_um'] = float(core.get_position())
            hardware = hardware_metadata(core) if params.get('capture_metadata') else {}
            with self.image_lock:
                image, metadata = self.images[result['image_id']]
                if operation == 'simulate':
                    metadata = {**metadata, **frame_calibration(core, image.shape, 'simulation')}
                metadata = {**metadata, **hardware, 'stage': stage,
                            'image_id': result['image_id']}
                if hardware:
                    metadata['hardware_snapshot_phase'] = 'acquisition'
                self.images[result['image_id']] = (image, metadata)
                self.preview = (result['image_id'], image, metadata)
                result['metadata'] = metadata
        return result

    def core_for(self, source):
        if source == 'simulate':
            return self.simulation
        if source != 'snap':
            raise ValueError('Source must be snap or simulate')
        return self.get_core()

    def channel_catalog(self, source):
        with self.lock:
            core = self.core_for(source)
            groups = names(core.get_available_config_groups())
            catalog = {group: names(core.get_available_configs(group)) for group in groups}
            catalog = {group: presets for group, presets in catalog.items() if presets}
            return {'groups': catalog, 'preferred': str(core.get_channel_group()),
                    'active': {group: str(core.get_current_config(group)) for group in catalog}}

    def device_catalog(self, source):
        if source == 'simulate':
            return {'devices': {}}
        with self.lock:
            core = self.core_for(source)
            devices = {}
            for device in names(core.get_loaded_devices()):
                devices[device] = [prop for prop in names(core.get_device_property_names(device))
                                   if not core.is_property_read_only(device, prop)
                                   and not core.is_property_pre_init(device, prop)]
            return {'devices': devices}

    def activate_preset(self, source, group, preset):
        if self.runner.snapshot()['running'] or self.navigation.snapshot()['running']:
            raise ValueError('Stop the experiment or stage navigation before changing presets')
        with self.lock:
            if self.runner.snapshot()['running'] or self.navigation.snapshot()['running']:
                raise ValueError('Stop the experiment or stage navigation before changing presets')
            core = self.core_for(source)
            groups = names(core.get_available_config_groups())
            if not isinstance(group, str) or group not in groups:
                raise ValueError('Unknown configuration group; read presets again')
            if group.lower() not in ('channel', 'objective') and group != str(core.get_channel_group()):
                raise ValueError('Only Channel and Objective presets can be activated here')
            if not isinstance(preset, str) or preset not in names(core.get_available_configs(group)):
                raise ValueError('Unknown preset; read presets again')
            core.set_config(group, preset)
            core.wait_for_config(group, preset)
            return self.channel_catalog(source)

    def position(self, source):
        with self.lock:
            core = self.core_for(source)
            if not core.get_xy_stage_device() or not core.get_focus_device():
                raise ValueError('Configure both XY and focus stages in Micro-Manager')
            return {'x': float(core.get_x_position()), 'y': float(core.get_y_position()),
                    'z': float(core.get_position())}

    def close(self):
        self.navigation.stop()
        self.runner.stop()
        super().close()


class Runner:
    def __init__(self, engine):
        self.engine = engine
        self.lock = engine.acquisitions.lock
        self.cancel = Event()
        self.thread = None
        self.on_positions_table = None
        self.positions_table = []
        self.working_directory = None
        self.nd_builders = {}
        self.acquired_frame = None
        self.output_frame = None
        self.on_alert = None
        self.program = []
        self.outputs = None
        self.last_image = None
        self.actions = 0
        self.forever_depth = 0
        self.variables = {}
        self.state = dict(status='idle', running=False, frames=0, error=None, block_id=None,
                          context={}, saved_path=None)

    def snapshot(self):
        with self.lock:
            return deepcopy(self.state)

    def update(self, **kwargs):
        with self.lock:
            self.state.update(kwargs)

    def start(self, program, source, positions=None):
        program = validate_program(program)
        positions = self.table_rows([] if positions is None else positions)
        if source not in ('snap', 'simulate'):
            raise ValueError('Choose Micro-Manager or simulated camera')
        with self.lock:
            if self.engine.closed.is_set():
                raise ValueError('Application is closing')
            if self.state['running'] or self.engine.acquisitions.active or self.engine.navigation.snapshot()['running']:
                raise ValueError('Stop live view, stage navigation or the current experiment first')
            self.working_directory = None
            self.nd_builders = {}
            self.acquired_frame = None
            self.output_frame = None
            self.program = deepcopy(program)
            self.positions_table = positions
            self.cancel.clear()
            self.forever_depth = 0
            self.variables = {}
            self.outputs, self.last_image, self.actions = None, None, 0
            self.state = dict(status='running', running=True, frames=0, error=None, block_id=None,
                              context={}, saved_path=None, output_summary=None, run_id=uuid4().hex, source=source)
            self.thread = Thread(target=self._run, args=(program, source), daemon=True)
            self.thread.start()
            return self.snapshot()

    def stop(self):
        with self.lock:
            if self.state['running']:
                self.cancel.set()
                self.state['status'] = 'stopping'
                with self.engine.script_lock:
                    for process in self.engine.script_processes:
                        self.engine.kill_script(process)
            return self.snapshot()

    def output_values(self):
        with self.lock:
            return deepcopy(self.outputs)

    def check(self):
        if self.cancel.is_set() or self.engine.closed.is_set():
            raise Cancelled()

    def move(self, core, target):
        xy, focus = core.get_xy_stage_device(), core.get_focus_device()
        if ('x' in target or 'y' in target) and not xy:
            raise ValueError('No XY stage configured in Micro-Manager')
        if 'z' in target and not focus:
            raise ValueError('No focus stage configured in Micro-Manager')
        if 'x' in target or 'y' in target:
            core.set_xy_position(float(target.get('x', core.get_x_position())),
                                 float(target.get('y', core.get_y_position())))
            core.wait_for_device(xy)
        if 'z' in target:
            core.set_position(float(target['z']))
            core.wait_for_device(focus)

    def _preflight(self, program, core):
        for node in program:
            kind = node['type']
            if kind in ('positions', 'move', 'move_position') and (not core.get_xy_stage_device() or not core.get_focus_device()):
                raise ValueError('XYZ movement needs configured XY and focus stages')
            if kind == 'z' and not core.get_focus_device():
                raise ValueError('Z stacks need a configured focus stage')
            if kind == 'property':
                device, prop, value = node['device'], node['property'], node['value']
                if device not in names(core.get_loaded_devices()):
                    raise ValueError('Device is no longer loaded; refresh devices')
                if prop not in names(core.get_device_property_names(device)):
                    raise ValueError('Property is no longer available; refresh devices')
                if core.is_property_read_only(device, prop) or core.is_property_pre_init(device, prop):
                    raise ValueError('Device property cannot be changed after initialization')
                allowed = names(core.get_allowed_property_values(device, prop))
                if allowed and value not in allowed:
                    raise ValueError(f'{device}.{prop}: value must be one of '+', '.join(allowed))
                if core.has_property_limits(device, prop):
                    self.engine.number(value, f'{device}.{prop}',
                                       float(core.get_property_lower_limit(device, prop)),
                                       float(core.get_property_upper_limit(device, prop)))
            if kind == 'preset':
                group = node['group']
                groups = names(core.get_available_config_groups())
                if group not in groups:
                    raise ValueError('Configuration group changed; read presets again')
                if node['role'] == 'objective' and group.lower() != 'objective':
                    raise ValueError('Choose an Objective configuration group')
                if node['role'] == 'channel' and group != str(core.get_channel_group()) and group.lower() != 'channel':
                    raise ValueError('Choose the configured Channel group')
                if node['preset'] not in names(core.get_available_configs(group)):
                    raise ValueError('Preset changed; read presets again')
            if kind == 'channels':
                available = names(core.get_available_configs(node['group']))
                if any(preset not in available for preset in node['channels']):
                    raise ValueError(f"Channel presets changed in {node['group']}; refresh them before running")
            if 'body' in node:
                self._preflight(node['body'], core)
            if 'otherwise' in node:
                self._preflight(node['otherwise'], core)

    def _run(self, program, source):
        try:
            with self.engine.lock:
                self.check()
                core = self.engine.core_for(source)
                self._preflight(program, core)
                self.started = monotonic()
                self._sequence(program, source, core, {})
            self.update(status='cancelled' if self.cancel.is_set() else 'completed', error=None)
        except Cancelled:
            self.update(status='cancelled')
        except Exception as exc:
            self.update(status='cancelled' if self.cancel.is_set() else 'error',
                        error=None if self.cancel.is_set() else str(exc))
        finally:
            self.update(running=False)

    def evaluate(self, expr):
        kind = expr['type']
        if kind == 'current_image':
            if not self.last_image or 'image_id' not in self.last_image:
                raise ValueError('Acquire an image before reading current image')
            return {'image_id': self.last_image['image_id']}
        if kind == 'pattern':
            return generate_pattern(expr, self.evaluate(expr['origin']))
        if kind == 'current_position':
            return self.engine.position(self.state['source'])
        if kind == 'table_positions':
            return deepcopy(self.positions_table)
        if kind == 'python_result':
            return self.python_result(expr['key'])
        if kind == 'python_positions':
            return self.python_positions()
        if kind == 'current_time':
            return time()
        if kind == 'literal':
            return expr['value']
        if kind == 'position':
            result = {axis: self.evaluate(expr[axis]) for axis in ('x', 'y', 'z')}
            for axis, value in result.items():
                if value_type(value) != 'number':
                    raise ValueError('Position coordinates must be numbers')
                self.engine.number(value, f'Position {axis}')
            return result
        if kind == 'axis':
            position = self.evaluate(expr['position'])
            if value_type(position) != 'position':
                raise ValueError('Expected a position value')
            return position[expr['axis']]
        if kind == 'list':
            return [self.evaluate(item) for item in expr['items']]
        if kind == 'get':
            name = expr['name']
            if name not in self.variables:
                raise ValueError(f'Global variable {name!r} has not been set')
            return self.variables[name]
        if kind == 'not':
            value = self.evaluate(expr['value'])
            if type(value) is not bool:
                raise ValueError('NOT requires a boolean')
            return not value
        if kind == 'logic':
            left = self.evaluate(expr['left'])
            if type(left) is not bool:
                raise ValueError('Boolean operators require booleans')
            op = expr['op']
            if op == 'and' and not left: return False
            if op == 'or' and left: return True
            right = self.evaluate(expr['right'])
            if type(right) is not bool:
                raise ValueError('Boolean operators require booleans')
            return left != right if op == 'xor' else right
        if kind == 'arithmetic':
            left, right = self.evaluate(expr['left']), self.evaluate(expr['right'])
            if type(left) not in (int, float) or type(right) not in (int, float):
                raise ValueError('Arithmetic operators require numbers')
            left = self.engine.number(left, 'Left operand')
            right = self.engine.number(right, 'Right operand')
            op = expr['op']
            if op in ('divide', 'modulo') and right == 0:
                raise ValueError('Cannot divide or take remainder by zero')
            try:
                if op == 'add': result = left + right
                elif op == 'subtract': result = left - right
                elif op == 'multiply': result = left * right
                elif op == 'divide': result = left / right
                elif op == 'modulo': result = left % right
                else: result = math.pow(left, right)
                return self.engine.number(result, 'Arithmetic result')
            except (OverflowError, ValueError) as exc:
                raise ValueError('Arithmetic result must be a finite real number') from exc
        left, right = self.evaluate(expr['left']), self.evaluate(expr['right'])
        if value_type(left) != value_type(right):
            raise ValueError('Comparison operands must have the same type')
        op = expr['op']
        if op == 'eq':
            return left == right
        if op == 'ne':
            return left != right
        if value_type(left) in ('boolean', 'position', 'list', 'image'):
            raise ValueError('Booleans, positions, lists and images support only = and ≠ comparisons')
        if op == 'lt': return left < right
        if op == 'le': return left <= right
        if op == 'gt': return left > right
        return left >= right

    def table_rows(self, values):
        if not isinstance(values, list) or len(values) > 10000:
            raise ValueError('Positions table requires a list of at most 10000 positions')
        rows = []
        for value in values:
            if not isinstance(value, dict):
                raise ValueError('Positions table requires XYZ positions')
            row = {'name': str(value.get('name', f'Position {len(rows)+1}'))}
            for axis in ('x', 'y', 'z'):
                coordinate = value.get(axis)
                if type(coordinate) not in (int, float):
                    raise ValueError(f'Position {axis} must be a number')
                row[axis] = self.engine.number(coordinate, f'Position {axis}')
            rows.append(row)
        return rows

    def assign(self, name, value):
        if name in self.variables and value_type(self.variables[name]) != value_type(value):
            raise ValueError(f'Global variable {name!r} cannot change type during a run')
        self.variables[name] = deepcopy(value)

    def _sequence(self, program, source, core, context):
        for node in program:
            self.check()
            self.actions += 1
            if self.actions > 1000000 and not self.forever_depth:
                raise ValueError('Experiment exceeded one million executed actions')
            self.update(block_id=node.get('id'), context=deepcopy(context))
            kind = node['type']
            if kind == 'set':
                self.assign(node['name'], self.evaluate(node['value']))
            elif kind == 'show_fiji':
                image = self.evaluate(node['image'])
                if value_type(image) != 'image':
                    raise ValueError('Show in Fiji requires an image value; connect current image or an image variable')
                show_in_fiji(self.engine, image, node.get('title') or 'Blocks4Mic image', self.cancel)
            elif kind == 'append':
                target = self.variables.get(node['name'])
                if not isinstance(target, list):
                    raise ValueError('Append requires an initialized global list')
                if len(target) >= 10000:
                    raise ValueError('Lists must contain at most 10000 items')
                target.append(deepcopy(self.evaluate(node['value'])))
            elif kind == 'working_directory':
                self.working_directory = working_directory_path(node.get('directory', ''))
            elif kind == 'table_add':
                value = self.evaluate(node['value'])
                additions = self.table_rows(value if isinstance(value, list) else [value])
                rows = self.table_rows(([] if node['clear'] else self.positions_table) + additions)
                self.positions_table = rows
                if self.on_positions_table:
                    self.on_positions_table(deepcopy(rows))
            elif kind == 'alert':
                value = self.evaluate(node['message'])
                message = str(value) if not isinstance(value, bool) else ('true' if value else 'false')
                if self.on_alert:
                    self.on_alert({'message': ' '.join(part for part in (message, node.get('text', '')) if part),
                                   'delay': node.get('delay', 1), 'color': node.get('color', '#ffffff')})
            elif kind == 'stop':
                self.cancel.set()
                raise Cancelled()
            elif kind == 'forever':
                self.forever_depth += 1
                try:
                    while True:
                        self.check()
                        self._sequence(node['body'], source, core, context)
                        # Yield between iterations, including workflows containing only values.
                        if self.cancel.wait(.001):
                            raise Cancelled()
                finally:
                    self.forever_depth -= 1
            elif kind == 'foreach':
                items = self.evaluate(node['list'])
                if not isinstance(items, list):
                    raise ValueError('For each requires a list')
                for index, item in enumerate(deepcopy(items)):
                    self.check()
                    self.actions += 1
                    if self.actions > 1000000 and not self.forever_depth:
                        raise ValueError('Experiment exceeded one million executed actions')
                    self.assign(node['name'], item)
                    self._sequence(node['body'], source, core, {**context, 'list_index': index})
            elif kind == 'move_position':
                position = self.evaluate(node['position'])
                if value_type(position) != 'position':
                    raise ValueError('Move requires a position value')
                self.move(core, position)
            elif kind == 'if':
                condition = self.evaluate(node['condition'])
                if not isinstance(condition, bool):
                    raise ValueError('If condition must evaluate to a boolean')
                self._sequence(node['body'] if condition else node['otherwise'], source, core, context)
            elif kind == 'time':
                start = monotonic()
                for index in range(int(node['count'])):
                    self.check()
                    delay = max(0, start+index*float(node['interval'])-monotonic())
                    if self.cancel.wait(delay):
                        raise Cancelled()
                    self._sequence(node['body'], source, core, {**context, 'time_index': index})
            elif kind == 'z':
                original = float(core.get_position())
                try:
                    for index in range(int(node['count'])):
                        self.check()
                        z = float(node['start'])+index*float(node['step'])
                        if node['mode'] == 'relative':
                            z += original
                        self.move(core, {'z': z})
                        self._sequence(node['body'], source, core, {**context, 'z_index': index, 'z_um': z})
                except Exception:
                    self.move(core, {'z': original})
                    raise
            elif kind == 'property':
                core.set_property(node['device'], node['property'], node['value'])
                core.wait_for_device(node['device'])
            elif kind == 'preset':
                core.set_config(node['group'], node['preset'])
                core.wait_for_config(node['group'], node['preset'])
            elif kind == 'channels':
                original = str(core.get_current_config(node['group']))
                try:
                    for index, preset in enumerate(node['channels']):
                        self.check()
                        core.set_config(node['group'], preset)
                        core.wait_for_config(node['group'], preset)
                        self._sequence(node['body'], source, core, {**context, 'channel_index': index,
                            'channel_group': node['group'], 'channel': preset})
                except Exception:
                    if original:
                        core.set_config(node['group'], original)
                        core.wait_for_config(node['group'], original)
                    raise
            elif kind == 'positions':
                original = {'x': float(core.get_x_position()), 'y': float(core.get_y_position()),
                            'z': float(core.get_position())}
                positions = self._positions(node, core)
                if not positions:
                    continue
                try:
                    for index, position in enumerate(positions):
                        self.check()
                        self.move(core, position)
                        self._sequence(node['body'], source, core, {**context, 'position_index': index,
                            'position_name': str(position.get('name', f'Position {index+1}'))})
                except Exception:
                    self.move(core, original)
                    raise
            elif kind == 'move':
                target = {axis: float(node[axis]) for axis in ('x', 'y', 'z')}
                if node['mode'] == 'relative':
                    target['x'] += core.get_x_position()
                    target['y'] += core.get_y_position()
                    target['z'] += core.get_position()
                for axis, value in target.items():
                    self.engine.number(value, f'{axis} target')
                self.move(core, target)
            elif kind in ('python', 'fiji'):
                if kind == 'fiji':
                    result = run_fiji(self.engine, {**node, 'timeout': 60}, self.last_image, self.cancel)
                else:
                    result = self.engine.run_script({'code': node['code'], 'timeout': 60,
                        'inputs': self.output_values()}, self.last_image)
                self.last_image = result
                with self.lock:
                    self.outputs = result['result']
                    self.output_frame = deepcopy(self.acquired_frame)
                outputs = result['result']
                count = outputs.get('number_of_objects') if isinstance(outputs, dict) else None
                self.update(output_summary={'available': True, 'number_of_objects': count,
                                            'stdout': result.get('script_stdout', '')[-1000:]})
            elif kind == 'nd_builder':
                self.last_image = build_nd(self, node, context)
                self.acquired_frame = None
            elif kind == 'acquire':
                exposure_params = ({'exposure': node['exposure']} if 'exposure' in node
                                   else {'use_current_exposure': True})
                payload = self.engine._execute(source, {**exposure_params,
                    'capture_metadata': node['save']}, None)
                context = {**context, 'timestamp': time(), 'elapsed_s': monotonic()-self.started,
                           'run_id': self.state['run_id']}
                if core.get_xy_stage_device():
                    context.update(x_um=float(core.get_x_position()), y_um=float(core.get_y_position()))
                if core.get_focus_device():
                    context['actual_z_um'] = float(core.get_position())
                with self.engine.image_lock:
                    image, metadata = self.engine.images[payload['image_id']]
                    self.acquired_frame = {
                        'width': image.shape[1], 'height': image.shape[0],
                        'x': context.get('x_um'), 'y': context.get('y_um'),
                        'z': context.get('actual_z_um'),
                        'calibration': deepcopy(metadata.get('pixel_to_stage'))}
                    metadata = frame_metadata(metadata, node, context, self)
                    self.engine.images[payload['image_id']] = (image, metadata)
                    self.engine.preview = (payload['image_id'], image, metadata)
                    payload['metadata'] = metadata
                saved = None
                if node['save']:
                    saved = self.engine._execute('save', {'filename':'enderblocks.tif',
                        'directory': str(self.working_directory) if self.working_directory else None}, payload)['saved_path']
                    payload['saved_path'] = saved
                self.last_image = payload
                self.update(frames=self.state['frames']+1, saved_path=saved, context=deepcopy(context))

    def _positions(self, node, core):
        if node.get('positions_source') == 'variable':
            return self.table_rows(self.evaluate(node['list']))
        if node.get('positions_source') == 'table':
            return deepcopy(self.positions_table)
        if node.get('positions_source', 'saved') == 'saved':
            return node['positions']
        return self.python_positions()

    def python_result(self, key):
        outputs = self.output_values()
        if not isinstance(outputs, dict):
            raise ValueError('Run Python processing first and return a result dictionary')
        if key not in outputs:
            raise ValueError(f'Python result has no key {key!r}')
        if key == 'positions':
            return self.python_positions()
        def convert(value, depth=0):
            if depth > 20:
                raise ValueError('Python result nesting exceeds 20 levels')
            if type(value) in (str, bool):
                return value
            if type(value) in (int, float):
                self.engine.number(value, 'Python result number')
                return value
            if isinstance(value, list):
                if len(value) > 10000:
                    raise ValueError('Lists must contain at most 10000 items')
                return [convert(item, depth+1) for item in value]
            if isinstance(value, dict) and all(axis in value for axis in ('x', 'y', 'z')):
                return self.validated_python_positions({
                    'coordinate_system': outputs.get('coordinate_system'), 'positions': [value]})[0]
            raise ValueError('Python result values must be numbers, strings, booleans, lists or XYZ stage positions')
        return convert(outputs[key])

    def python_positions(self):
        return self.validated_python_positions(self.output_values())

    def validated_python_positions(self, outputs):
        if not isinstance(outputs, dict) or not isinstance(outputs.get('positions'), list):
            raise ValueError('Python must output a result dictionary containing a positions list')
        positions = outputs['positions']
        if len(positions) > 10000:
            raise ValueError('Python returned more than 10000 positions')
        result = []
        for position in positions:
            if not isinstance(position, dict):
                raise ValueError('Python positions must be dictionaries containing stage x, y, z')
            is_pixel = outputs.get('coordinate_system') == 'image_pixels' or position.get('unit') == 'px'
            if is_pixel:
                if not (self.output_frame or {}).get('calibration'):
                    raise ValueError('Processing positions are not stage coordinates: configure Pixel Size Calibration and its affine transform in Micro-Manager before reading pixel positions')
                frame = self.output_frame
                if not frame or any(frame.get(axis) is None for axis in ('x', 'y', 'z')):
                    raise ValueError('Pixel conversion needs an acquired image with XYZ stage coordinates')
                for axis in ('x', 'y'):
                    if type(position.get(axis)) not in (int, float):
                        raise ValueError(f'Pixel {axis} must be a number')
                    self.engine.number(position[axis], f'Pixel {axis}')
                dx = position['x'] - (frame['width']-1)/2
                dy = position['y'] - (frame['height']-1)/2
                matrix = frame['calibration']
                position = {**position,
                    'x': frame['x'] + matrix['xx']*dx + matrix['xy']*dy,
                    'y': frame['y'] + matrix['yx']*dx + matrix['yy']*dy,
                    'z': frame['z'], 'unit': 'um'}
            elif outputs.get('coordinate_system') != 'stage_um' and position.get('unit') not in ('um', 'µm'):
                raise ValueError('Processing positions are not stage coordinates in micrometers. Tag pixel outputs coordinate_system: image_pixels and configure Pixel Size Calibration in Micro-Manager.')
            if any(isinstance(position.get(axis), bool) for axis in ('x', 'y', 'z')):
                raise ValueError('Python stage coordinates must be numbers, not booleans')
            for axis in ('x', 'y', 'z'):
                if not isinstance(position.get(axis), (int, float)):
                    raise ValueError(f'Python stage {axis} must be a number')
            # Validate the whole list before the first movement.
            result.append({'name': str(position.get('name', f'Object {len(result)+1}')),
                           **{axis: self.engine.number(position.get(axis), f'Python stage {axis}')
                              for axis in ('x', 'y', 'z')}})
        return result
