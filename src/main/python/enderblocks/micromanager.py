"""Non-blocking UI support for the local Micro-Manager application."""
import json
import os
from pathlib import Path
import subprocess
from time import monotonic


DEFAULT_LAUNCHER = Path(__file__).resolve().parents[2] / 'micromanager' / 'launch-mm.sh'


def probe_micro_manager():
    """Check the actual ZMQ bridge response without sharing acquisition sockets."""
    try:
        import zmq
        with zmq.Context.instance().socket(zmq.REQ) as connection:
            connection.setsockopt(zmq.LINGER, 0)
            connection.setsockopt(zmq.SNDTIMEO, 400)
            connection.connect('tcp://127.0.0.1:4827')
            connection.send_json({'command': 'connect', 'debug': False})
            if not connection.poll(400):
                return False
            response = json.loads(connection.recv_multipart()[0].decode('iso-8859-1'))
            return isinstance(response, dict) and response.get('type') != 'exception' and 'version' in response
    except Exception:
        return False


class MicroManagerConnection:
    """Called serially from a dedicated worker; never starts hardware acquisition."""
    def __init__(self, launcher=DEFAULT_LAUNCHER):
        self.launcher = Path(launcher)
        self.process = None
        self.started = None
        self.pending_launcher = None

    def status(self):
        if probe_micro_manager():
            self.started = None
            status = {'state': 'online', 'message': 'Micro-Manager ZMQ bridge is responding on port 4827.'}
            if self.pending_launcher is not None:
                status['successful_launcher'] = str(self.pending_launcher)
                self.pending_launcher = None
            return status
        if self.process is not None:
            code = self.process.poll()
            if code not in (None, 0):
                self.started = None
                failed = self.pending_launcher is not None
                self.pending_launcher = None
                return {'state': 'offline', 'message': f'Micro-Manager launcher exited with code {code}. Choose its launch script to retry.',
                        'launch_failed': failed}
            if self.started is not None and monotonic() - self.started < 120:
                return {'state': 'starting', 'message': 'Waiting for Micro-Manager. Complete startup and enable the pycro-manager/ZMQ server on port 4827.'}
            if code is None:
                return {'state': 'unavailable', 'message': 'Micro-Manager was launched, but its bridge is unavailable. Enable the pycro-manager/ZMQ server on port 4827.'}
            if self.pending_launcher is not None:
                self.pending_launcher = None
                return {'state': 'offline', 'message': 'Micro-Manager startup timed out without a responding bridge. Choose its launch script to retry.',
                        'launch_failed': True}
        return {'state': 'offline', 'message': f'Click to launch {self.launcher}. Enable the pycro-manager/ZMQ server in Micro-Manager.'}

    def launch(self, launcher=None):
        status = self.status()
        if status['state'] != 'offline':
            return status
        if launcher is not None:
            self.launcher = Path(launcher).expanduser().resolve()
        if not self.launcher.is_file() or not os.access(self.launcher, os.X_OK):
            raise ValueError(f'Micro-Manager launcher is missing or not executable: {self.launcher}')
        self.process = subprocess.Popen([str(self.launcher)], cwd=str(self.launcher.parent),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
        self.started = monotonic()
        self.pending_launcher = self.launcher.resolve()
        return {'state': 'starting', 'message': 'Launching Micro-Manager. Complete startup and enable its pycro-manager/ZMQ server.'}
