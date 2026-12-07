"""Memory lifetime and image-value semantics, independent of a Fiji UI."""
from multiprocessing import shared_memory
from contextlib import closing
import numpy as np
import pytest

import blocks4mic_host as host
from enderblocks.runtime import BlocksEngine, value_type, validate_program


class HostTask:
    cancel_requested = False

    def __init__(self, failure=None, cancel=False):
        self.failure, self.cancel = failure, cancel
        self.name = None
        self.image = None

    def update(self, info):
        if info['kind'] == 'cancel_macro':
            host.receive(info['id'], {'error': 'cancelled'})
            return
        descriptor = info['image']
        self.name = descriptor['name']
        with closing(shared_memory.SharedMemory(name=self.name)) as memory:
            self.image = np.ndarray(descriptor['shape'], dtype=descriptor['dtype'], buffer=memory.buf).copy()
        if not self.cancel:
            host.receive(info['id'], {'error': self.failure} if self.failure else {'results': {'found': True}})


@pytest.mark.parametrize('failure,cancel', [(None,False),('bad macro',False),(None,True)])
def test_shared_memory_is_released_after_acknowledgement(failure, cancel):
    task = HostTask(failure, cancel)
    host.configure(task)
    image = np.arange(24,dtype=np.uint16).reshape(4,6)[::2,::2]
    try:
        if failure or cancel:
            with pytest.raises(ValueError, match='bad macro|exceeded'):
                host.request('fiji_macro',image,{},.1,code='results="{}";')
        else:
            assert host.request('fiji_macro',image,{},1,code='results="{}";') == {'found':True}
        np.testing.assert_array_equal(task.image,image)
        assert not host._pending
        with pytest.raises(FileNotFoundError):
            shared_memory.SharedMemory(name=task.name)
    finally:
        host.configure(None)


def test_image_variables_hold_references_to_the_original_frame(tmp_path):
    engine = BlocksEngine(tmp_path)
    try:
        first = engine.store(np.zeros((2,2),dtype=np.uint16))
        engine.runner.last_image = first
        value = engine.runner.evaluate({'type':'current_image'})
        engine.runner.assign('raw',value)
        engine.runner.last_image = engine.store(np.ones((2,2),dtype=np.uint16))
        stored = engine.runner.evaluate({'type':'get','name':'raw'})
        assert value_type(stored) == 'image'
        assert stored['image_id'] == first['image_id']
        engine.images.pop(first['image_id'])
        from enderblocks.fiji import image_data
        with pytest.raises(ValueError,match='expired'):
            image_data(engine,stored)
        with pytest.raises(ValueError,match='cannot change type'):
            engine.runner.assign('raw',1)
    finally:
        engine.close()


def test_show_block_requires_a_connected_image_expression():
    with pytest.raises(ValueError,match='Invalid expression'):
        validate_program([{'type':'show_fiji','title':'example'}])
    assert validate_program([{'type':'show_fiji','image':{'type':'current_image'},'title':'example'}])
