import time
import pytest
from test_enderblocks import engine, acquire


def calibrated_frame(engine):
    engine.core.pixel_size_um = .5
    engine.core.pixel_size_affine = [.5, 0, 0, 0, .5, 0]
    return engine.execute('snap', {'exposure': 1}, None)


def test_eased_navigation_moves_xy_and_refreshes_without_saving(engine):
    frame = calibrated_frame(engine)
    original = engine.images[frame['image_id']][1].copy()
    engine.navigation.start('snap', 30, 25, frame['image_id'], exposure=1, duration=.15)
    engine.navigation.thread.join(3)
    assert engine.navigation.snapshot()['status'] == 'completed'
    moves = [(x,y) for kind,x,y in engine.core.moves if kind == 'xy']
    assert len(moves) >= 3
    assert any(20 < x < 30 and 25 < y < 30 for x,y in moves)
    assert all(a[0] <= b[0] and a[1] >= b[1] for a,b in zip(moves, moves[1:]))
    assert moves[-1] == (30,25)
    assert engine.core.z == 5
    assert engine.preview_snapshot()[2]['stage']['x_um'] == 30
    assert engine.preview_snapshot()[2]['stage']['y_um'] == 25
    assert engine.images[frame['image_id']][1] == original
    assert not list(engine.output_dir.glob('*.tif'))


def test_navigation_stop_does_not_continue_to_target(engine):
    frame = calibrated_frame(engine)
    engine.navigation.start('snap', 100, 100, frame['image_id'], duration=.8)
    deadline = time.monotonic()+2
    while len(engine.core.moves) < 2 and time.monotonic() < deadline:
        time.sleep(.01)
    engine.acquisitions.stop()
    engine.navigation.thread.join(3)
    assert engine.navigation.snapshot()['status'] == 'cancelled'
    assert engine.core.x < 100


def test_navigation_and_experiments_are_exclusive(engine):
    frame = calibrated_frame(engine)
    engine.navigation.start('snap', 30, 25, frame['image_id'], duration=.3)
    try:
        with pytest.raises(ValueError, match='stage navigation'):
            engine.runner.start([acquire()], 'snap')
        with pytest.raises(ValueError, match='current stage move'):
            engine.navigation.start('snap', 31, 26, frame['image_id'])
        with pytest.raises(ValueError, match='stage navigation'):
            engine.activate_preset('snap', 'Channel', 'Red')
    finally:
        engine.navigation.stop()
        engine.navigation.thread.join(3)
    engine.runner.start([{'type': 'forever', 'body': [{'type':'set','name':'n','value':{'type':'literal','value':1}}]}], 'snap')
    try:
        with pytest.raises(ValueError, match='Stop the experiment'):
            engine.navigation.start('snap', 30, 25, frame['image_id'])
    finally:
        engine.runner.stop()
        engine.runner.thread.join(3)


def test_navigation_rejects_wrong_source_and_uncalibrated_images(engine):
    frame = engine.execute('snap', {}, None)
    with pytest.raises(ValueError, match='calibration'):
        engine.navigation.start('snap', 30, 25, frame['image_id'])
    with pytest.raises(ValueError, match='camera source'):
        engine.navigation.start('simulate', 30, 25, frame['image_id'])
    with pytest.raises(ValueError, match='fresh image'):
        engine.navigation.start('snap', 30, 25, 'expired')


def test_navigation_acquires_only_at_final_target(engine):
    frame = calibrated_frame(engine)
    captures = []
    engine.core.snap_image = lambda: captures.append((engine.core.x, engine.core.y))
    engine.navigation.start('snap', 30, 25, frame['image_id'], exposure=1, duration=.15)
    engine.navigation.thread.join(3)
    assert engine.navigation.snapshot()['status'] == 'completed'
    assert captures == [(30, 25)]


def test_snap_waits_for_xy_and_focus_before_exposure(engine):
    events = []
    engine.core.wait_for_device = lambda device: events.append(('wait', device))
    engine.core.snap_image = lambda: events.append(('snap',))
    engine.execute('snap', {}, None)
    assert events == [('wait', engine.core.get_xy_stage_device()),
                      ('wait', engine.core.get_focus_device()), ('snap',)]


def test_stage_timeout_prevents_exposure(engine):
    captures = []
    def timeout(device):
        raise TimeoutError('Stage did not finish moving')
    engine.core.wait_for_device = timeout
    engine.core.snap_image = lambda: captures.append(True)
    with pytest.raises(TimeoutError, match='Stage'):
        engine.execute('snap', {}, None)
    assert captures == []


def test_live_pauses_until_navigation_finishes(engine):
    captures = []
    engine.core.snap_image = lambda: captures.append((engine.core.x, engine.core.y))
    with engine.navigation.lock:
        engine.navigation.state['running'] = True
    engine.acquisitions.start({'source':'snap', 'frames':1, 'interval':.02, 'save':False})
    time.sleep(.08)
    assert captures == []
    with engine.navigation.lock:
        engine.core.x, engine.core.y = 30, 25
        engine.navigation.state['running'] = False
    deadline = time.monotonic() + 2
    while engine.acquisitions.active and time.monotonic() < deadline:
        time.sleep(.01)
    assert captures == [(30, 25)]
