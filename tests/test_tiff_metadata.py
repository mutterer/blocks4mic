from datetime import datetime, timezone
import json
import re
import numpy as np
import tifffile
import pytest
from enderblocks.runtime import BlocksEngine
from enderblocks.tiff_metadata import save_tiff
from test_enderblocks import engine, acquire, run


PATTERN = r'(?:img_|(?:p\d{3,}_)?(?:c\d{3,}_)?(?:z\d{3,}_)?(?:t\d{3,}_)?)(?:\d{8}T\d{6}_\d{6}Z)\.tif'


def test_timestamp_filenames_are_collision_safe_and_info_matches_description(tmp_path, monkeypatch):
    frozen = datetime(2026, 11, 17, 12, 30, 45, 123456, tzinfo=timezone.utc)
    monkeypatch.setattr('enderblocks.tiff_metadata.utc_now', lambda: frozen)
    pixels = np.arange(12, dtype=np.uint16).reshape(3,4)
    paths = [save_tiff(pixels, {'channel': 'DAPI', 'unit': 'µm'}, tmp_path, 'old.tif', True) for _ in range(2)]
    assert paths[0] != paths[1]
    from pathlib import Path
    assert Path(paths[0]).name == 'img_20261117T123045_123456Z.tif'
    assert Path(paths[1]).name == 'img_20261117T123045_123457Z.tif'
    for path in paths:
        assert re.fullmatch(PATTERN, Path(path).name)
        with tifffile.TiffFile(path) as tif:
            description = tif.pages[0].tags['ImageDescription'].value
            assert tif.pages[0].tags[50839].value['Info'] == description
            metadata = json.loads(description)
            assert metadata['unit'] == 'µm'
            assert metadata['shape'] == [3,4]
            np.testing.assert_array_equal(tif.asarray(), pixels)


def test_acquisition_metadata_contains_actual_hardware_state_and_full_context(engine):
    core = engine.core
    core.get_loaded_devices = lambda: ['Camera','Objective']
    core.get_device_property_names = lambda device: ['Gain'] if device == 'Camera' else ['Label']
    core.get_property = lambda device, prop: '2.5' if device == 'Camera' else 'Nikon 20X'
    core.get_camera_device = lambda: 'Camera'
    core.get_exposure = lambda: 25
    core.get_available_config_groups = lambda: ['Channel','Objective']
    core.get_available_configs = lambda group: ['Green','Red'] if group == 'Channel' else ['Nikon 10X','Nikon 20X']
    original_current = core.get_current_config
    core.get_current_config = lambda group: original_current(group) if group == 'Channel' else 'Nikon 20X'
    program = [{'type':'time','count':2,'interval':0,'body':[
        {'type':'positions','positions':[{'name':'ROI α','x':10,'y':20,'z':3}], 'body':[
            {'type':'channels','group':'Channel','channels':['Green','Red'],'body':[
                {'type':'z','mode':'relative','start':-1,'step':1,'count':2,'body':[acquire(True)]}]}]}]}]
    status = run(engine, program)
    assert status['status'] == 'completed', status
    files = list(engine.output_dir.glob('p*_c*_z*_t*_*.tif'))
    assert len(files) == 8
    all_indices = set()
    for file in files:
        assert re.fullmatch(PATTERN, file.name)
        with tifffile.TiffFile(file) as tif:
            data = json.loads(tif.pages[0].description)
            assert tif.pages[0].tags[50839].value['Info'] == tif.pages[0].description
        indices = data['indices']
        expected_prefix = '_'.join(label+f'{indices[key]:03d}' for label,key in [('p','position_index'),('c','channel_index'),('z','z_index'),('t','time_index')])+'_'
        assert file.name.startswith(expected_prefix)
        all_indices.add((indices['time_index'], indices['position_index'], indices['channel_index'], indices['z_index']))
        assert data['stage']['x_um'] == 10 and data['stage']['y_um'] == 20
        assert data['stage']['z_um'] in (2,3)
        assert data['acquisition']['position_name'] == 'ROI α'
        assert data['channel']['name'] in ('Green','Red')
        assert data['objective']['name'] == 'Nikon 20X'
        assert data['objective']['preset_index'] == 1
        assert data['device_properties']['Camera']['Gain'] == '2.5'
        assert data['micro_manager_tags']['Width'] == 64
        assert data['workflow']['program'] == program
        assert data['workflow']['run_id'] == status['run_id']
        assert data['acquisition']['exposure_ms'] == 25
        assert data['file']['filename'] == file.name
        assert data['acquired_at_utc'].endswith('Z')
    assert len(all_indices) == 8


def test_missing_device_metadata_does_not_lose_image(engine):
    engine.core.get_loaded_devices = lambda: ['Camera']
    engine.core.get_device_property_names = lambda device: ['Unavailable']
    def fail(*args): raise RuntimeError('property temporarily unavailable')
    engine.core.get_property = fail
    status = run(engine, [acquire(True)])
    assert status['status'] == 'completed', status
    with tifffile.TiffFile(status['saved_path']) as tif:
        data = json.loads(tif.pages[0].description)
    assert data['device_properties']['Camera']['Unavailable'] is None
    assert any(error['field'] == 'Camera.Unavailable' for error in data['metadata_read_errors'])
    assert data['indices']['time_index'] is None
    assert data['indices']['frame_index'] == 0


def test_fiji_macro_reads_same_json_as_image_description(tmp_path):
    """Use the installed ImageJ engine when available, without opening a GUI."""
    from pathlib import Path
    import shutil
    import subprocess
    import pytest
    import os
    fiji = os.environ.get('FIJI_HOME')
    if not fiji:
        pytest.skip('Set FIJI_HOME for the optional ImageJ metadata integration test')
    jars = Path(fiji) / 'jars'
    ij_jars = list(jars.glob('ij-*.jar'))
    if not ij_jars or not shutil.which('javac') or not shutil.which('java'):
        pytest.skip('ImageJ Java runtime is not installed locally')
    source = tmp_path / 'MetadataMacroCheck.java'
    source.write_text('''
import ij.ImagePlus;
import ij.WindowManager;
import ij.io.Opener;
import ij.macro.Interpreter;
public class MetadataMacroCheck {
 public static void main(String[] args) throws Exception {
  ImagePlus image = new Opener().openImage(args[0]);
  if(image == null) throw new Exception("TIFF failed to open");
  WindowManager.setTempCurrentImage(image);
  Interpreter macro = new Interpreter();
  macro.run("lower = getMetadata(\\\"info\\\"); upper = getMetadata(\\\"Info\\\");");
  String lower = macro.getStringVariable("lower");
  if(lower == null || !lower.equals(image.getOriginalFileInfo().description.trim()))
   throw new Exception("Info does not match ImageDescription");
  if(!lower.equals(macro.getStringVariable("upper")))
   throw new Exception("Case mismatch");
  if(!lower.contains("time_index")) throw new Exception("Missing acquisition metadata");
  System.out.println("Fiji macro metadata verified");
 }
}
''')
    subprocess.run(['javac','-cp',str(ij_jars[0]),str(source)],check=True,capture_output=True,text=True)
    for pixels in (np.zeros((3,4),dtype=np.uint16), np.zeros((3,4,3),dtype=np.uint8), np.zeros((3,4,3),dtype=np.uint16)):
        image = save_tiff(pixels, {'indices': {'time_index': 2}}, tmp_path, 'ignored.tif', True)
        result = subprocess.run(['java','-Djava.awt.headless=true','-cp',str(tmp_path)+':'+str(ij_jars[0]),
                                 'MetadataMacroCheck',image],capture_output=True,text=True,timeout=20)
        assert result.returncode == 0, result.stdout+result.stderr
        assert 'Fiji macro metadata verified' in result.stdout


def test_cached_image_without_hardware_can_still_be_saved(tmp_path):
    engine = BlocksEngine(tmp_path)
    try:
        frame = engine.store(np.zeros((3,4),dtype=np.uint16))
        saved = engine.execute('save', {}, frame)
        assert engine.core is None
        with tifffile.TiffFile(saved['saved_path']) as tif:
            assert json.loads(tif.pages[0].description)['application'] == 'Blocks4Mic'
        frame = engine.store(np.zeros((3,4),dtype=np.uint16), {'source':'Micro-Manager'})
        def disconnected(source): raise RuntimeError('bridge disconnected')
        engine.core_for = disconnected
        saved = engine.execute('save', {}, frame)
        with tifffile.TiffFile(saved['saved_path']) as tif:
            data = json.loads(tif.pages[0].description)
            assert data['metadata_read_errors'][0]['field'] == 'hardware_snapshot'
    finally:
        engine.close()


@pytest.mark.parametrize('indices,prefix', [
    ({'position_index': 0, 'channel_index': 1, 'z_index': 2, 'time_index': 3}, 'p000_c001_z002_t003_'),
    ({'time_index': 12, 'position_index': None}, 't012_'),
    ({'position_index': 5, 'channel_index': 0}, 'p005_c000_'),
    ({'z_index': 1000}, 'z1000_'),
    ({'frame_index': 1}, 'img_'),
    ({}, 'img_'),
])
def test_filename_uses_only_existing_indices(tmp_path, indices, prefix):
    from pathlib import Path
    saved = save_tiff(np.zeros((2,2),dtype=np.uint16), {'indices':indices}, tmp_path, 'unused.tif', True)
    name = Path(saved).name
    assert name.startswith(prefix)
    assert re.fullmatch(re.escape(prefix)+r'\d{8}T\d{6}_\d{6}Z\.tif', name)
