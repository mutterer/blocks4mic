from unittest.mock import Mock
import pytest
from enderblocks import micromanager


def test_launches_requested_script_once_and_waits_for_bridge(tmp_path, monkeypatch):
    launcher = tmp_path / 'launch-mm.sh'
    launcher.write_text('#!/bin/sh\nexit 0\n')
    launcher.chmod(0o755)
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: False)
    process = Mock()
    process.poll.return_value = None
    popen = Mock(return_value=process)
    monkeypatch.setattr(micromanager.subprocess, 'Popen', popen)
    connection = micromanager.MicroManagerConnection(launcher)
    assert connection.status()['state'] == 'offline'
    assert connection.launch()['state'] == 'starting'
    assert connection.pending_launcher == launcher.resolve()
    assert connection.launch()['state'] == 'starting'
    popen.assert_called_once()
    assert popen.call_args.args == ([str(launcher)],)
    assert popen.call_args.kwargs['cwd'] == str(tmp_path)
    assert popen.call_args.kwargs['start_new_session']
    connection.started -= 121
    assert connection.status()['state'] == 'unavailable'
    connection.launch()
    popen.assert_called_once()  # Do not duplicate a running MM with a disabled bridge.
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: True)
    status = connection.status()
    assert status['state'] == 'online'
    assert status['successful_launcher'] == str(launcher.resolve())
    assert 'successful_launcher' not in connection.status()


def test_connected_micro_manager_is_not_launched(monkeypatch):
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: True)
    popen = Mock()
    monkeypatch.setattr(micromanager.subprocess, 'Popen', popen)
    assert micromanager.MicroManagerConnection().launch()['state'] == 'online'
    popen.assert_not_called()


def test_missing_launcher_reports_path(tmp_path, monkeypatch):
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: False)
    with pytest.raises(ValueError, match='missing or not executable'):
        micromanager.MicroManagerConnection(tmp_path / 'missing.sh').launch()


def test_launcher_failure_reports_exit_code(monkeypatch):
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: False)
    connection = micromanager.MicroManagerConnection()
    connection.process = Mock()
    connection.process.poll.return_value = 2
    connection.pending_launcher = connection.launcher
    status = connection.status()
    assert 'code 2' in status['message']
    assert status['launch_failed']
    assert not connection.status()['launch_failed']
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: True)
    assert 'successful_launcher' not in connection.status()


def test_exited_launcher_without_bridge_times_out_once(monkeypatch):
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: False)
    connection = micromanager.MicroManagerConnection()
    connection.process = Mock()
    connection.process.poll.return_value = 0
    connection.started = micromanager.monotonic() - 121
    connection.pending_launcher = connection.launcher
    assert connection.status()['launch_failed']
    assert 'launch_failed' not in connection.status()


def test_selected_script_replaces_failed_launcher(tmp_path, monkeypatch):
    script = tmp_path / 'Micro Manager launcher.sh'
    script.write_text('#!/bin/sh\nexit 0\n')
    script.chmod(0o755)
    monkeypatch.setattr(micromanager, 'probe_micro_manager', lambda: False)
    process = Mock()
    process.poll.return_value = None
    popen = Mock(return_value=process)
    monkeypatch.setattr(micromanager.subprocess, 'Popen', popen)
    connection = micromanager.MicroManagerConnection(tmp_path / 'missing.sh')
    assert connection.launch(str(script))['state'] == 'starting'
    assert connection.launcher == script.resolve()
    popen.assert_called_once_with([str(script.resolve())], cwd=str(tmp_path),
        stdin=micromanager.subprocess.DEVNULL, stdout=micromanager.subprocess.DEVNULL,
        stderr=micromanager.subprocess.DEVNULL, start_new_session=True)
