"""Launch recovery stays on the Qt thread and only reports verified successes."""
from types import SimpleNamespace
from time import monotonic, sleep
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QComboBox, QWidget

from enderblocks.app import Bridge
from enderblocks.runtime import BlocksEngine


@pytest.fixture
def ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    engine = BlocksEngine(tmp_path / 'images')
    preview = SimpleNamespace(source=QComboBox())
    preview.source.addItem('Hardware', 'snap')
    preview.source.addItem('Simulation', 'simulate')
    bridge = Bridge(engine, preview, tmp_path, parent, mm_launcher=tmp_path / 'remembered.sh')
    yield app, bridge, parent
    parent.cleaned = True
    bridge.mm_pool.shutdown(wait=True, cancel_futures=True)
    bridge.pool.shutdown(wait=True, cancel_futures=True)
    bridge.store_pool.shutdown(wait=True, cancel_futures=True)
    app.processEvents()
    engine.close()
    parent.close()


def wait(app, check):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        app.processEvents()
        if check():
            return
        sleep(.01)
    raise AssertionError('Micro-Manager UI callback timed out')


def test_failure_prompts_on_ui_thread_retries_and_saves_only_after_online(ui, tmp_path, monkeypatch):
    app, bridge, parent = ui
    script = tmp_path / 'selected.sh'
    launch = Mock(side_effect=[ValueError('missing launcher'), {'state': 'starting', 'message': 'starting'}])
    bridge.mm_connection.launch = launch
    saved = Mock()
    bridge.on_mm_launcher_success = saved
    def choose(*args):
        assert QThread.currentThread() == app.thread()
        return str(script), ''
    chooser = Mock(side_effect=choose)
    monkeypatch.setattr('enderblocks.app.QFileDialog.getOpenFileName', chooser)
    bridge.launchMicroManager()
    wait(app, lambda: launch.call_count == 2 and bridge.mm_launch_future.done())
    app.processEvents()
    chooser.assert_called_once()
    assert launch.call_args.args == (str(script),)
    saved.assert_not_called()
    bridge.mm_connection.status = Mock(return_value={'state': 'online', 'message': 'ready',
                                                     'successful_launcher': str(script)})
    bridge.checkMicroManager()
    wait(app, lambda: saved.called)
    saved.assert_called_once_with(str(script))


def test_cancelled_chooser_keeps_saved_launcher_and_does_not_retry(ui, monkeypatch):
    app, bridge, parent = ui
    original = bridge.mm_connection.launcher
    bridge.mm_connection.launch = Mock(side_effect=ValueError('failed'))
    saved = Mock()
    bridge.on_mm_launcher_success = saved
    chooser = Mock(return_value=('', ''))
    monkeypatch.setattr('enderblocks.app.QFileDialog.getOpenFileName', chooser)
    bridge.launchMicroManager()
    wait(app, lambda: chooser.called)
    bridge.mm_connection.launch.assert_called_once_with()
    assert bridge.mm_connection.launcher == original
    saved.assert_not_called()


def test_late_process_failure_prompts_once_and_existing_connection_does_not_save(ui, monkeypatch):
    app, bridge, parent = ui
    bridge.mm_connection.status = Mock(side_effect=[
        {'state':'offline','message':'exited with code 2','launch_failed':True},
        {'state':'offline','message':'offline'}, {'state':'online','message':'already running'}])
    chooser = Mock(return_value=('', ''))
    monkeypatch.setattr('enderblocks.app.QFileDialog.getOpenFileName', chooser)
    bridge.on_mm_launcher_success = Mock()
    for i in range(3):
        bridge.checkMicroManager()
        wait(app, lambda: bridge.mm_future.done())
        app.processEvents()
    chooser.assert_called_once()
    bridge.on_mm_launcher_success.assert_not_called()
