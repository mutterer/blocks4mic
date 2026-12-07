"""Readable hardware state and stable, explicit acquisition metadata."""
from enderblocks.tiff_metadata import json_value, utc_now


def mm_names(value):
    try:
        return [str(item) for item in value]
    except TypeError:
        return [str(value.get(i)) for i in range(value.size())]


def hardware_metadata(core):
    errors = []
    def read(label, operation, default=None):
        try:
            return operation()
        except Exception as exc:
            errors.append({'field': label, 'error': str(exc)})
            return default
    devices = {}
    for device in read('loaded_devices', lambda: mm_names(core.get_loaded_devices()), []):
        devices[device] = {}
        properties = read(device+'.properties', lambda: mm_names(core.get_device_property_names(device)), [])
        for prop in properties:
            devices[device][prop] = read(device+'.'+prop, lambda: str(core.get_property(device, prop)))
    configurations = {}
    for group in read('configuration_groups', lambda: mm_names(core.get_available_config_groups()), []):
        configurations[group] = {
            'preset': read(group+'.preset', lambda: str(core.get_current_config(group))),
            'available_presets': read(group+'.presets', lambda: mm_names(core.get_available_configs(group)), [])}
    channel_group = read('channel_group', lambda: str(core.get_channel_group()))
    objective_group = next((group for group in configurations if group.lower() == 'objective'), None)
    def preset(group):
        config = configurations.get(group, {})
        name, choices = config.get('preset'), config.get('available_presets', [])
        return {'group': group, 'name': name, 'preset_index': choices.index(name) if name in choices else None}
    result = {
        'hardware_snapshot_at_utc': utc_now().isoformat().replace('+00:00', 'Z'),
        'device_properties': devices, 'configuration_presets': configurations,
        'channel': preset(channel_group), 'objective': preset(objective_group)}
    for key, method in [('camera_device','get_camera_device'), ('xy_stage_device','get_xy_stage_device'),
                        ('focus_device','get_focus_device'), ('exposure_ms','get_exposure')]:
        if hasattr(core, method):
            result[key] = read(key, lambda: getattr(core, method)())
    if errors:
        result['metadata_read_errors'] = errors
    return json_value(result)


def frame_metadata(metadata, block, context, runner):
    """Keep historical experiment keys and add a predictable analysis schema."""
    record = dict(metadata)
    record.update(application='Blocks4Mic', metadata_schema='blocks4mic.acquisition.v1')
    indices = {key: context.get(key) for key in
               ('time_index','position_index','channel_index','z_index','list_index')}
    indices['frame_index'] = runner.state['frames']
    record['indices'] = indices
    record['experiment'] = dict(context)
    record['acquisition'] = {
        'block_id': block.get('id'), 'exposure_ms': metadata.get('exposure_ms', block.get('exposure')),
        'save_tiff': block['save'], 'position_name': context.get('position_name'),
        'timestamp_unix_s': metadata.get('timestamp_unix_s', context['timestamp']),
        'acquired_at_utc': metadata.get('acquired_at_utc'), 'elapsed_s': context['elapsed_s'],
        'channel': record.get('channel'), 'objective': record.get('objective')}
    record['workflow'] = {
        'run_id': runner.state['run_id'], 'source': runner.state['source'],
        'program': runner.program, 'globals': runner.variables,
        'positions_table': runner.positions_table, 'latest_python_result': runner.outputs,
        'working_directory': str(runner.working_directory or runner.engine.output_dir)}
    return json_value(record)


def complete_record(metadata):
    record = dict(metadata)
    record.setdefault('application', 'Blocks4Mic')
    record.setdefault('metadata_schema', 'blocks4mic.acquisition.v1')
    context, series = record.get('experiment', {}), record.get('series', {})
    record.setdefault('indices', {
        'frame_index': series.get('index'), 'time_index': series.get('index'),
        'position_index': context.get('position_index'), 'channel_index': context.get('channel_index'),
        'z_index': context.get('z_index'), 'list_index': context.get('list_index')})
    record.setdefault('acquisition', {
        'exposure_ms': record.get('exposure_ms'), 'acquired_at_utc': record.get('acquired_at_utc'),
        'timestamp_unix_s': record.get('timestamp_unix_s'),
        'channel': record.get('channel'), 'objective': record.get('objective')})
    return json_value(record)
