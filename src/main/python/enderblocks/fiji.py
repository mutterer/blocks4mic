"""Appose requests to the parent Fiji interpreter; results is a JSON dictionary string."""
import json
import re

from .tiff_metadata import json_value


RESULTS_MACRO = '''// Runs inside the Fiji instance that launched Blocks4Mic.
// Assign the output JSON dictionary to results; Appose returns it to Blocks4Mic.
// The transferred image is already selected and stays hidden during processing.
// Detect bright objects on a dark background, like the Python example.
// Add "light" to the options only for dark objects on a light background.
run("Find Maxima...", "prominence=100 output=[Point Selection]");
positions = "[";
number_of_objects = 0;
if (selectionType() == 10) {
    getSelectionCoordinates(xs, ys);
    number_of_objects = xs.length;
    for (i = 0; i < xs.length; i++) {
        if (i > 0) positions += ",";
        positions += "{\\"x\\":" + d2s(xs[i], 0) + ",\\"y\\":" + d2s(ys[i], 0) + "}";
    }
}
positions += "]";
results = "{\\"positions\\":" + positions + ",\\"number_of_objects\\":" + number_of_objects + ",\\"coordinate_system\\":\\"image_pixels\\"}";
close();
'''


def image_data(engine, payload):
    if not isinstance(payload, dict) or 'image_id' not in payload:
        raise ValueError('Acquire an image before running Fiji processing')
    with engine.image_lock:
        if payload['image_id'] not in engine.images:
            raise ValueError('Image reference expired')
        image, metadata = engine.images[payload['image_id']]
    return image, json_value(metadata)


def run_fiji(engine, params, payload, cancel=None):
    image, metadata = image_data(engine, payload)
    timeout = engine.number(params.get('timeout', 60), 'Fiji timeout', .1, 3600)
    # Migrate the old input-opening statement without changing the analysis.
    code = re.sub(r'\bopen\s*\(\s*getArgument\s*\(\s*\)\s*\)\s*;',
                  '/* The shared-memory input image is already selected. */', params['code'])
    from blocks4mic_host import request
    results = request('fiji_macro', image, metadata, timeout, cancel, code=code)
    if not isinstance(results, dict):
        raise ValueError('Fiji results must be a JSON dictionary')
    json.dumps(results, allow_nan=False)
    if 'positions' in results and (not isinstance(results['positions'], list)
                                  or len(results['positions']) > 10000):
        raise ValueError('Fiji positions must be a list with at most 10000 items')
    return {**payload, 'result': results, 'script_stdout': ''}


def show_in_fiji(engine, payload, title='Blocks4Mic image', cancel=None):
    image, metadata = image_data(engine, payload)
    from blocks4mic_host import request
    return request('show_image', image, metadata, 120, cancel, title=title)
