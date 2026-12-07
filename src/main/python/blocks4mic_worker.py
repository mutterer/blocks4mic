"""Entry points invoked by the Fiji Appose plugin on the worker's main thread."""
import os
import json
from pathlib import Path
import sys

import blocks4mic_host


def launch(task, smoke=False, mm_launcher=None):
    blocks4mic_host.configure(task)
    os.environ.setdefault('BLOCKS4MIC_DATA_DIR', str(Path.home() / '.blocks4mic-fiji-appose'))
    os.environ.setdefault('MPLCONFIGDIR', str(Path(os.environ['BLOCKS4MIC_DATA_DIR']) / 'matplotlib'))
    if Path('/usr/share/glib-2.0/schemas').is_dir():
        os.environ['GSETTINGS_SCHEMA_DIR'] = '/usr/share/glib-2.0/schemas'
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from enderblocks.app import Window
    from enderblocks.fiji import RESULTS_MACRO
    app = QApplication.instance() or QApplication(['Blocks4Mic'])
    app.setApplicationName('Blocks4Mic')
    state = Path(os.environ['BLOCKS4MIC_DATA_DIR'])
    window = Window(state, mm_launcher=mm_launcher)
    window.bridge.on_mm_launcher_success = lambda path: task.update(
        info={'kind': 'mm_launcher_success', 'path': path})
    window.setWindowTitle('Blocks4Mic - Blocks programming for Smart Microscopy')
    app.aboutToQuit.connect(window.cleanup)
    window.show()
    task.update(info={'kind': 'ready', 'python_pid': os.getpid()})
    poll = QTimer()
    def check_parent():
        if task.cancel_requested or not task._worker.running:
            blocks4mic_host.disconnected()
            window.close()
            app.quit()
    poll.timeout.connect(check_parent)
    poll.start(100)
    if smoke:
        # Exercise the real editor, acquisition, host macro, and Python-result getter.
        timer = QTimer()
        phase = {'started': False}
        def check_smoke():
            if not phase['started']:
                answers = []
                window.page.runJavaScript('Boolean(window.enderblocks && window.enderblocks.ready)', answers.append)
                phase['answers'] = answers
                phase['started'] = True
                return
            if not phase.get('running'):
                answers = phase.get('answers', [])
                if not answers:
                    return
                if not answers[0]:
                    phase['started'] = False
                    return
                if not phase.get('compiling'):
                    nodes = [
                        # Old saved blocks must be removed while preserving the chain.
                        {'type':'pixel_calibration','fields':{'XX':99,'XY':0,'YX':0,'YY':99}},
                        {'type':'camera_acquire_current','fields':{'SAVE':False}},
                        {'type':'nd_builder','fields':{'AXIS':'C'}},
                        {'type':'global_set','fields':{'NAME':'raw_image'},'inputs':{'VALUE':{'block':{'type':'current_image'}}}},
                        {'type':'fiji_processing','extraState':{'code':RESULTS_MACRO},'fields':{'TIMEOUT':60}},
                        {'type':'global_set','fields':{'NAME':'count'},'inputs':{'VALUE':{'block':{'type':'python_result','fields':{'KEY':'number_of_objects'}}}}},
                        {'type':'show_in_fiji','fields':{'TITLE':'Appose explicit display test'},'inputs':{'IMAGE':{'block':{'type':'global_get','fields':{'NAME':'raw_image'}}}}}]
                    chain = nodes[-1]
                    for node in reversed(nodes[:-1]):
                        node['next'] = {'block':chain}
                        chain = node
                    workspace = {'blocks':{'languageVersion':0,'blocks':[{'type':'experiment','next':{'block':chain}}]}}
                    script = '(() => {const p=window.enderblocks.getProject();p.workspace='+json.dumps(workspace)+';window.enderblocks.loadProject(p);window.enderblocks.loadProject(window.enderblocks.getProject());return JSON.stringify(window.enderblocks.compileProgram());})()'
                    phase['compiled'] = []
                    window.page.runJavaScript(script, phase['compiled'].append)
                    phase['compiling'] = True
                    return
                if not phase['compiled']:
                    return
                program = json.loads(phase['compiled'][0])
                assert 'exposure' not in program[0]
                assert all('timeout' not in node for node in program if node['type'] in ('python','fiji'))
                assert program[-1]['type'] == 'show_fiji'
                assert program[1]['type'] == 'nd_builder'
                assert program[2]['value']['type'] == 'current_image'
                assert not any(node['type'] == 'calibration' for node in program)
                window.engine.runner.start(program, 'simulate')
                phase['running'] = True
                return
            status = window.engine.runner.snapshot()
            if not status['running']:
                timer.stop()
                task.outputs['smoke_status'] = status
                task.outputs['smoke_results'] = window.engine.runner.output_values()
                task.outputs['getter_count'] = window.engine.runner.variables.get('count')
                task.outputs['pixel_size_um'] = window.engine.preview_snapshot()[2].get('pixel_size_um')
                task.outputs['field_of_view_um'] = window.engine.preview_snapshot()[2].get('field_of_view_um')
                window.grab().save(str(state / 'smoke.png'))
                window.close()
                app.quit()
        timer.timeout.connect(check_smoke)
        timer.start(100)
    try:
        app.exec()
    finally:
        poll.stop()
        window.cleanup()
        blocks4mic_host.disconnected()
    task.outputs['closed'] = True


def backend_smoke(task, expected_host_marker):
    """Called by the Java integration harness; no GUI or second JVM required."""
    import tempfile
    import numpy as np
    from enderblocks.engine import Engine
    from enderblocks.fiji import RESULTS_MACRO, run_fiji
    blocks4mic_host.configure(task)
    with tempfile.TemporaryDirectory(prefix='blocks4mic-appose-test-') as folder:
        engine = Engine(folder)
        image = np.zeros((64, 64), dtype=np.uint16)
        for x, y in [(12, 10), (30, 30), (48, 50)]:
            image[y, x] = 1000
        try:
            payload = engine.store(image)
            for saved in (False, True):
                if saved:
                    payload = {**payload, 'saved_path': '/not-a-real-file/no-image.tif'}
                result = run_fiji(engine, {'code': RESULTS_MACRO, 'timeout': 30}, payload)
                assert result['result']['number_of_objects'] == 3, result
                assert {(p['x'], p['y']) for p in result['result']['positions']} == {(12,10),(30,30),(48,50)}
                task.outputs['with_saved_path' if saved else 'unsaved'] = result['result']
            assert not list(Path(folder).glob('*.tif'))
            # Old saved macros can keep their input-opening line without a file.
            legacy = 'open(getArgument());\n' + RESULTS_MACRO
            assert run_fiji(engine, {'code': legacy, 'timeout': 30}, payload)['result']['number_of_objects'] == 3
            pixel_macro = r'''getDimensions(w,h,c,z,t);
results = "{\"width\":"+w+",\"height\":"+h+",\"channels\":"+c+",\"bits\":"+bitDepth+",\"sample\":"+getPixel(2,1)+"}";'''
            for dtype in ('bool', 'uint8', 'uint16', 'float32', 'float64', '>u2'):
                pixels = np.arange(6).reshape(2,3).astype(dtype)
                before = pixels.copy()
                result = run_fiji(engine, {'code': pixel_macro, 'timeout': 30}, engine.store(pixels))['result']
                assert result['width'] == 3 and result['height'] == 2 and result['channels'] == 1, result
                assert result['sample'] == float(pixels[1,2]), result
                expected_bits = 8 if dtype in ('bool','uint8') else 16 if dtype in ('uint16','>u2') else 32
                assert result['bits'] == expected_bits, result
                np.testing.assert_array_equal(before, pixels)
            # Strided inputs retain their orientation and values.
            pixels = np.arange(24, dtype=np.uint16).reshape(4,6)[::2,::2]
            result = run_fiji(engine, {'code': pixel_macro, 'timeout': 30}, engine.store(pixels))['result']
            assert result['sample'] == int(pixels[1,2]), result
            rgb = np.zeros((2,3,3), dtype=np.uint8)
            rgb[1,2] = [10,20,30]
            result = run_fiji(engine, {'code': pixel_macro, 'timeout': 30}, engine.store(rgb))['result']
            assert result['bits'] == 24 and result['sample'] == (10<<16 | 20<<8 | 30), result
            rgb = rgb.astype(np.uint16) * 1000
            code = pixel_macro.replace('getDimensions(w,h,c,z,t);', 'getDimensions(w,h,c,z,t); Stack.setChannel(2);')
            result = run_fiji(engine, {'code': code, 'timeout': 30}, engine.store(rgb))['result']
            assert result['channels'] == 3 and result['bits'] == 16 and result['sample'] == 20000, result
            # XYCZT is converted to ImageJ's C-fastest hyperstack plane order.
            pixels = np.arange(3*2*2*3*2, dtype=np.uint16).reshape(3,2,2,3,2)
            code = r'''getDimensions(w,h,c,z,t); Stack.setPosition(2,3,2);
results="{\"width\":"+w+",\"height\":"+h+",\"c\":"+c+",\"z\":"+z+",\"t\":"+t+",\"sample\":"+getPixel(2,1)+"}";'''
            result = run_fiji(engine, {'code':code,'timeout':30}, engine.store(pixels, {'axes':'XYCZT'}))['result']
            assert result == {'width':3,'height':2,'c':2,'z':3,'t':2,'sample':int(pixels[2,1,1,2,1])}, result
            task.outputs['xyczt'] = result
            task.outputs['pixel_types'] = 'bool, uint8, uint16, float32, float64, big-endian, strided, RGB8, RGB16'
            # Fiji operates on a private ImageJ copy, not the cached scientific pixels.
            before = image.copy()
            run_fiji(engine, {'code': 'setPixel(0,0,123); results="{}";', 'timeout':30}, payload)
            np.testing.assert_array_equal(before, image)
            result = run_fiji(engine, {'code': 'results = "{\\"found\\":true,\\"score\\":2.5}";', 'timeout': 30}, payload)
            assert result['result'] == {'found': True, 'score': 2.5}
            task.outputs['custom'] = result['result']
            calibrated = engine.store(image, {'pixel_size_um':.25,
                'field_of_view_um':{'width':16,'height':16}})
            code = r'''getPixelSize(unit,pw,ph,pd); results="{\"width\":"+pw+",\"height\":"+ph+"}";'''
            result = run_fiji(engine, {'code':code,'timeout':30}, calibrated)
            assert result['result'] == {'width':.25,'height':.25}, result
            task.outputs['fiji_pixel_size_um'] = result['result']
            code = 'results = "{\\"host_marker\\":\\"" + call("java.lang.System.getProperty", "blocks4mic.host.marker") + "\\"}";'
            result = run_fiji(engine, {'code': code, 'timeout': 30}, payload)
            assert result['result']['host_marker'] == expected_host_marker, result
            task.outputs['host_marker'] = result['result']['host_marker']
            for code, expected in [('results = "not JSON";', 'macro failed'),
                                   ('results = "[]";', 'dictionary'),
                                   ('while (1) { wait(10); }', 'exceeded')]:
                try:
                    run_fiji(engine, {'code': code, 'timeout': .5}, payload)
                except ValueError as error:
                    assert expected.lower() in str(error).lower(), error
                else:
                    raise AssertionError('Expected Fiji failure or timeout')
            result = run_fiji(engine, {'code': 'results = "{\\"alive\\":true}";', 'timeout': 30}, payload)
            assert result['result']['alive'] is True
            task.outputs['recovered_after_timeout'] = True
        finally:
            engine.close()
