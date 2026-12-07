"""Micro-Manager remains the sole physical pixel-calibration authority."""
from copy import deepcopy
from types import SimpleNamespace
import math
import pytest

from enderblocks.calibration import frame_calibration
from enderblocks.runtime import BlocksEngine
from test_enderblocks import FakeMM, acquire, run


class ObjectiveCore(FakeMM):
    def __init__(self):
        super().__init__()
        self.objective = '10x'
        self.binning = 1

    def get_available_config_groups(self): return ['Channel', 'Objective']
    def get_available_configs(self, group):
        return ['10x', '20x'] if group == 'Objective' else super().get_available_configs(group)
    def get_current_config(self, group):
        return self.objective if group == 'Objective' else super().get_current_config(group)
    def set_config(self, group, preset):
        if group == 'Objective': self.objective = preset
        else: super().set_config(group, preset)
    def get_pixel_size_um(self): return (1 if self.objective == '10x' else .5) * self.binning
    def get_pixel_size_affine(self):
        size = self.get_pixel_size_um()
        return [0, -size, 123, size, 0, -456]


def test_objective_change_updates_next_frame_and_preserves_old_results(tmp_path):
    engine = BlocksEngine(tmp_path)
    engine.core = ObjectiveCore()
    try:
        program = [acquire(), {'type':'python','code':
            'result={"positions":[{"x":35.5,"y":33.5}],"coordinate_system":"image_pixels"}'},
            {'type':'preset','role':'objective','group':'Objective','preset':'20x'}, acquire(),
            {'type':'set','name':'targets','value':{'type':'python_result','key':'positions'}}]
        status = run(engine, program)
        assert status['status'] == 'completed', status
        first = next(iter(engine.images.values()))[1]
        latest = engine.preview_snapshot()[2]
        assert first['pixel_size_um'] == 1
        assert first['field_of_view_um'] == {'width':64,'height':64}
        assert latest['pixel_size_um'] == .5
        assert latest['field_of_view_um'] == {'width':32,'height':32}
        assert latest['pixel_to_stage'] == {'xx':0,'xy':-.5,'yx':.5,'yy':0}
        assert engine.runner.variables['targets'][0] == {'name':'Object 1','x':18,'y':34,'z':5}
        assert engine.core.moves == []
        old = deepcopy(first)
        engine.core.binning = 2
        engine.execute('snap', {}, None)
        assert engine.preview_snapshot()[2]['field_of_view_um'] == {'width':64,'height':64}
        assert first == old
    finally:
        engine.close()


@pytest.mark.parametrize('size,affine', [
    (0,[1,0,0,0,1,0]), (float('nan'),[1,0,0,0,1,0]),
    (1,[0]*6), (1,[1,2,0,2,4,0]), (1,[1,0,0,0,float('inf'),0]),
    (.5,[1,0,0,0,1,0]), (1,[1,0]),
])
def test_invalid_or_stale_calibration_never_enables_stage_mapping(size, affine):
    core = SimpleNamespace(get_pixel_size_um=lambda:size, get_pixel_size_affine=lambda:affine)
    record = frame_calibration(core, (20,40))
    assert record['pixel_to_stage'] is None
    assert 'Micro-Manager' in record['calibration_error']
    if math.isfinite(size) and size > 0:
        assert record['field_of_view_um'] == {'width':40*size,'height':20*size}


def test_mm_vector_order_flips_translation_and_binning_are_not_guessed():
    class Vector:
        def size(self): return 6
        def get(self, i): return [-.25, 0, 999, 0, .25, -999][i]
    core = SimpleNamespace(get_pixel_size_um=lambda:.25, get_pixel_size_affine=Vector)
    record = frame_calibration(core, (20,40))
    assert record['pixel_to_stage'] == {'xx':-.25,'xy':0,'yx':0,'yy':.25}
    assert record['field_of_view_um'] == {'width':10,'height':5}


def test_missing_affine_keeps_size_but_blocks_pixel_navigation_and_results(tmp_path):
    engine = BlocksEngine(tmp_path)
    engine.core = FakeMM()
    engine.core.pixel_size_um = .5
    try:
        frame = engine.execute('snap', {}, None)
        metadata = frame['metadata']
        assert metadata['pixel_size_um'] == .5
        assert metadata['pixel_to_stage'] is None
        assert metadata['field_of_view_um'] == {'width':32,'height':32}
        with pytest.raises(ValueError, match='Micro-Manager'):
            engine.navigation.start('snap',20,30,frame['image_id'])
        status = run(engine, [acquire(), {'type':'python','code':
            'result={"positions":[{"x":32,"y":32}],"coordinate_system":"image_pixels"}'},
            {'type':'set','name':'targets','value':{'type':'python_result','key':'positions'}}])
        assert status['status'] == 'error'
        assert 'Micro-Manager' in status['error']
        assert engine.core.moves == []
    finally:
        engine.close()


def test_mm_read_failure_does_not_prevent_acquisition(tmp_path):
    engine = BlocksEngine(tmp_path)
    engine.core = FakeMM()
    def fail(): raise RuntimeError('pixel size unavailable')
    engine.core.get_pixel_size_um = fail
    try:
        frame = engine.execute('snap', {}, None)
        assert frame['shape'] == [64,64]
        assert frame['metadata']['pixel_to_stage'] is None
        assert 'pixel size unavailable' in frame['metadata']['calibration_error']
    finally:
        engine.close()
