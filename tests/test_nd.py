"""Builder axis order, nesting, immutable outputs, and downstream Python."""
import numpy as np
import pytest
from enderblocks.nd import append_image
from enderblocks.camera import intensity_image
from enderblocks.runtime import validate_program
from test_enderblocks import engine, acquire, run


def test_xyczt_non_square_pixels_rgb_and_append_axes():
    frame = np.arange(6,dtype=np.uint16).reshape(2,3)
    first = append_image(None, frame, 'C')
    assert first.shape == (3,2,1,1,1)
    np.testing.assert_array_equal(first[:,:,0,0,0], frame.T)
    for axis, index in [('C',2),('Z',3),('T',4)]:
        stack = append_image(first, frame+10, axis)
        assert stack.shape[index] == 2
        np.testing.assert_array_equal(np.take(stack,1,axis=index).squeeze(), (frame+10).T)
    rgb = np.arange(18,dtype=np.uint8).reshape(2,3,3)
    np.testing.assert_array_equal(append_image(None,rgb,'C')[:,:,:,0,0], rgb.transpose(1,0,2))
    np.testing.assert_array_equal(first[:,:,0,0,0], frame.T)
    with pytest.raises(ValueError,match='matching'):
        append_image(first,np.zeros((4,3),dtype=frame.dtype),'C')


def test_channel_builder_passes_full_array_to_python_and_resets_each_run(engine):
    program = [{'type':'channels','group':'Channel','channels':['Green','Red'],'body':[
        acquire(), {'type':'nd_builder','id':'channels','axis':'C'}]},
        {'type':'python','code':'assert image.shape == (64,64,2,1,1)\nresult={"shape":list(image.shape)}'}]
    for _ in range(2):
        status = run(engine,program)
        assert status['status'] == 'completed', status
        assert engine.runner.output_values()['shape'] == [64,64,2,1,1]
        assert engine.preview_snapshot()[2]['axes'] == 'XYCZT'


def test_nested_c_z_t_builders_reset_inner_scopes_and_preserve_values(engine):
    def snap(): engine.core.pixels[:] = (engine.core.z*10 + (1 if engine.core.preset=='Green' else 2))
    engine.core.snap_image = snap
    program = [{'type':'time','count':2,'interval':0,'body':[
        {'type':'z','mode':'absolute','count':3,'start':0,'step':1,'body':[
            {'type':'channels','group':'Channel','channels':['Green','Red'],'body':[
                acquire(),{'type':'nd_builder','id':'c','axis':'C'}]},
            {'type':'nd_builder','id':'z','axis':'Z'}]},
        {'type':'nd_builder','id':'t','axis':'T'}]}]
    status = run(engine,program)
    assert status['status'] == 'completed', status
    _, array, metadata = engine.preview_snapshot()
    assert array.shape == (64,64,2,3,2)
    for t in range(2):
        for z in range(3):
            for c in range(2):
                assert np.all(array[:,:,c,z,t] == z*10+c+1)
    np.testing.assert_array_equal(intensity_image(array), np.full((64,64),22))
    assert metadata['nd_shape'] == [64,64,2,3,2]


def test_builder_requires_input_and_valid_axis(engine):
    status=run(engine,[{'type':'nd_builder','id':'builder','axis':'Z'}])
    assert status['status']=='error' and 'Acquire' in status['error']
    with pytest.raises(ValueError,match='axis'):
        validate_program([{'type':'nd_builder','id':'builder','axis':'X'}])


def test_xyczt_tiff_roundtrip_keeps_axis_order_and_values(engine):
    import json
    import tifffile
    array=np.arange(3*2*2*3*2,dtype=np.uint16).reshape(3,2,2,3,2)
    payload=engine.store(array, {'axes':'XYCZT'})
    saved=engine._execute('save',{'filename':'stack.tif'},payload)
    with tifffile.TiffFile(saved['saved_path']) as tiff:
        np.testing.assert_array_equal(tiff.asarray(),array)
        record=json.loads(tiff.pages[0].description)
        assert record['axes']=='XYCZT'
        assert record['image']['width']==3 and record['image']['height']==2


def test_append_axis_is_independent_of_enclosing_loop_type(engine):
    status=run(engine,[{'type':'time','count':3,'interval':0,'body':[
        acquire(),{'type':'nd_builder','id':'c','axis':'C'}]}])
    assert status['status']=='completed', status
    assert engine.preview_snapshot()[1].shape == (64,64,3,1,1)


def test_two_channel_builder_instances_share_accumulator(engine):
    def snap():
        engine.core.pixels[:] = 11 if engine.core.preset == 'Green' else 22
    engine.core.snap_image = snap
    program = [
        {'type':'preset','role':'channel','group':'Channel','preset':'Green'},
        acquire(), {'type':'nd_builder','id':'first','axis':'C'},
        {'type':'preset','role':'channel','group':'Channel','preset':'Red'},
        acquire(), {'type':'nd_builder','id':'second','axis':'C'}]
    for _ in range(2):
        status = run(engine, program)
        assert status['status'] == 'completed', status
        array = engine.preview_snapshot()[1]
        assert array.shape == (64,64,2,1,1)
        assert np.all(array[:,:,0,0,0] == 11)
        assert np.all(array[:,:,1,0,0] == 22)


def test_sibling_builders_reset_when_outer_dimension_consumes_stack(engine):
    status = run(engine, [{'type':'time','count':2,'interval':0,'body':[
        {'type':'z','mode':'absolute','count':3,'start':0,'step':1,'body':[
            acquire(), {'type':'nd_builder','id':'c1','axis':'C'},
            acquire(), {'type':'nd_builder','id':'c2','axis':'C'},
            {'type':'nd_builder','id':'z','axis':'Z'}]},
        {'type':'nd_builder','id':'t','axis':'T'}]}])
    assert status['status'] == 'completed', status
    assert engine.preview_snapshot()[1].shape == (64,64,2,3,2)
