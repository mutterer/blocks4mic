"""Qt/Blockly interface launched by the parent Fiji Appose service."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QObject, Signal, Slot, QTimer, QUrl, Qt
from PySide6.QtWidgets import QMainWindow, QDockWidget, QFileDialog, QScrollArea
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEnginePage

from enderblocks.preview import Preview
from .runtime import BlocksEngine, SIM_CHANNELS, working_directory_path
from .samples import OBJECT_DETECTION
from .fiji import RESULTS_MACRO
from .store import list_blocks
from .micromanager import MicroManagerConnection


class EditorPage(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):
        print(f'Blocks4Mic editor: {message} ({Path(source).name}:{line})', flush=True, file=sys.stderr)


class CameraPanel(Preview):
    def __init__(self, engine, parent=None):
        super().__init__(engine, parent)
        self.navigation_error = None
        self.image.mpl_connect('button_press_event', self.on_image_click)
        self.image.setToolTip('Double-click an image point to center it with a smooth XY stage move. Requires calibration; unavailable during experiments.')

    def on_image_click(self, event):
        if not event.dblclick or event.button != 1 or event.inaxes is not self.axes or self.artist is None:
            return
        if self.image.toolbar and self.image.toolbar.mode:
            return
        try:
            if not self.stage_coordinates:
                raise ValueError('Configure Pixel Size Calibration and its affine transform in Micro-Manager before image navigation')
            if event.xdata is None or event.ydata is None:
                return
            column, row = self.pixel_to_axes.inverted().transform((event.xdata, event.ydata))
            height, width = self.frame_shape
            if not (-.5 <= column < width-.5 and -.5 <= row < height-.5):
                return
            self.navigation_error = None
            self.engine.navigation.start(self.source.currentData(), event.xdata, event.ydata,
                                         self.last_key, exposure=self.exposure.value())
            self.status.setText('Moving stage…')
        except Exception as exc:
            self.navigation_error = str(exc)
            self.status.setText(self.navigation_error)

    def refresh(self):
        previous_frame = self.last_key
        super().refresh()
        if self.last_key != previous_frame:
            self.navigation_error = None
        navigation = self.engine.navigation.snapshot()
        running = self.engine.runner.snapshot()['running'] or navigation['running']
        self.source.setEnabled(not running and self.job_id is None)
        self.exposure.setEnabled(not running and self.job_id is None)
        self.interval.setEnabled(not running and self.job_id is None)
        if navigation['running']:
            self.status.setText('Moving stage…')
        elif navigation['error']:
            self.status.setText(navigation['error'])
        elif self.navigation_error:
            self.status.setText(self.navigation_error)
        elif not running and self.job_id is None and self.engine.acquisitions.active is None:
            status = self.engine.runner.snapshot()
            self.status.setText(status['error'] or f"{status['status']} · {status['frames']} images")


class Bridge(QObject):
    event = Signal(str)
    resultReady = Signal(str)
    mmTaskFinished = Signal(object)

    def __init__(self, engine, preview, state_dir, parent, mm_launcher=None):
        super().__init__(parent)
        self.engine, self.preview = engine, preview
        self.state_dir = Path(state_dir)
        self.state_file = self.state_dir / 'project.json'
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Blocks4Mic-MM')
        self.mm_connection = MicroManagerConnection(mm_launcher) if mm_launcher else MicroManagerConnection()
        self.on_mm_launcher_success = None
        self.mm_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Blocks4Mic-MM-status')
        self.store_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Blocks4Mic-store')
        self.store_future = None
        self.mm_future = None
        self.mm_launch_future = None
        self.resultReady.connect(self.event.emit)
        self.mmTaskFinished.connect(self.micro_manager_finished)
        self.engine.runner.on_alert = lambda alert: self.resultReady.emit(
            json.dumps({'kind': 'alert', **alert}))
        self.engine.runner.on_positions_table = lambda positions: self.resultReady.emit(
            json.dumps({'kind': 'positions_table', 'positions': positions}))
        self.project = self.load_project()
        self.preview.source.setCurrentIndex(1 if self.project.get('source', 'simulate') == 'simulate' else 0)
        self.preview.source.currentIndexChanged.connect(self.source_changed)

    def load_project(self):
        if self.state_file.exists():
            try:
                project = json.loads(self.state_file.read_text())
                self.validate_project(project)
                return project
            except (ValueError, OSError) as exc:
                print(f'Could not restore Blocks4Mic project: {exc}', flush=True, file=sys.stderr)
        return {'version':1, 'source':'simulate', 'workspace':None,
                'positions':[{'name':'Position 1','x':0,'y':0,'z':0}],
                'catalogs':{'simulate':SIM_CHANNELS, 'snap':{}}, 'selections':{}}

    @staticmethod
    def validate_project(project):
        if not isinstance(project, dict) or project.get('version') != 1:
            raise ValueError('Expected an Blocks4Mic version 1 project')
        if project.get('workspace') is not None and not isinstance(project.get('workspace'), dict):
            raise ValueError('Invalid Blockly workspace')
        if not isinstance(project.get('positions', []), list):
            raise ValueError('Invalid positions list')
        if project.get('source') not in ('snap', 'simulate'):
            raise ValueError('Unknown camera source')
        if not isinstance(project.get('catalogs', {}), dict) or not isinstance(project.get('selections', {}), dict):
            raise ValueError('Invalid channel settings')

    def emit_event(self, kind, **kwargs):
        self.event.emit(json.dumps({'kind':kind, **kwargs}))

    def micro_manager_task(self, launch=False, launcher=None):
        if self.mm_launch_future is not None and not self.mm_launch_future.done():
            return
        if not launch and self.mm_future is not None and not self.mm_future.done():
            return
        def work():
            try:
                if launch:
                    status = self.mm_connection.launch() if launcher is None else self.mm_connection.launch(launcher)
                else:
                    status = self.mm_connection.status()
                return {'status': status}
            except Exception as exc:
                return {'status': {'state': 'offline', 'message': str(exc), 'launch_failed': launch},
                        'error': str(exc)}
        self.mm_future = self.mm_pool.submit(work)
        if launch:
            self.mm_launch_future = self.mm_future
        def finished(future):
            if not future.cancelled():
                self.mmTaskFinished.emit(future.result())
        self.mm_future.add_done_callback(finished)

    @Slot(object)
    def micro_manager_finished(self, response):
        # Future callbacks only deliver data; dialogs and preference notifications
        # run here on the Qt main thread, after the launch future is complete.
        if getattr(self.parent(), 'cleaned', False):
            return
        status = dict(response['status'])
        successful_launcher = status.pop('successful_launcher', None)
        launch_failed = status.pop('launch_failed', False)
        if response.get('error'):
            self.emit_event('error', message=response['error'])
        self.emit_event('mm_connection', **status)
        if successful_launcher and self.on_mm_launcher_success:
            try:
                self.on_mm_launcher_success(successful_launcher)
            except Exception as exc:
                self.emit_event('error', message=f'Could not remember the Micro-Manager launch script: {exc}')
        if launch_failed:
            current = self.mm_connection.launcher
            directory = current.parent if current.parent.is_dir() else Path.home()
            path, _ = QFileDialog.getOpenFileName(
                self.parent(), 'Select Micro-Manager launch script', str(directory),
                'Launch scripts (*.sh *.command *.bat *.cmd);;All files (*)')
            if path:
                self.micro_manager_task(launch=True, launcher=path)

    @Slot()
    def checkMicroManager(self):
        self.micro_manager_task()

    @Slot()
    def launchMicroManager(self):
        self.micro_manager_task(launch=True)

    def source_changed(self):
        self.project['source'] = self.preview.source.currentData()
        self.emit_event('source', source=self.project['source'])

    @Slot()
    def readStore(self):
        if self.store_future is not None and not self.store_future.done():
            return
        def work():
            try:
                return {'kind':'store', 'ok':True, **list_blocks()}
            except Exception as error:
                return {'kind':'store', 'ok':False, 'error':str(error)}
        self.store_future = self.store_pool.submit(work)
        def finished(future):
            if not future.cancelled() and not getattr(self.parent(), 'cleaned', False):
                self.resultReady.emit(json.dumps(future.result()))
        self.store_future.add_done_callback(finished)

    @Slot(result=str)
    def bootstrap(self):
        return json.dumps({'ok':True, 'project':self.project, 'output_dir':str(self.engine.output_dir), 'sample_code':OBJECT_DETECTION, 'fiji_macro':RESULTS_MACRO})

    def decode_project(self, text):
        if len(text) > 2_000_000:
            raise ValueError('Project is larger than 2 MB')
        project = json.loads(text)
        self.validate_project(project)
        project['source'] = self.preview.source.currentData()
        return project

    @Slot(str, result=str)
    def saveProject(self, text):
        try:
            self.project = self.decode_project(text)
            temporary = self.state_file.with_suffix('.tmp')
            temporary.write_text(json.dumps(self.project, indent=2))
            temporary.replace(self.state_file)
            return json.dumps({'ok':True})
        except Exception as exc:
            return json.dumps({'ok':False, 'error':str(exc)})

    @Slot(str, result=str)
    def newWorkflow(self, text):
        try:
            if self.engine.runner.snapshot()['running'] or self.engine.acquisitions.active or self.engine.navigation.snapshot()['running']:
                raise ValueError('Stop the experiment or live view before starting a new workflow')
            project = self.decode_project(text)
            project['workspace'] = {'blocks': {'languageVersion': 0, 'blocks': [
                {'type': 'experiment', 'x': 55, 'y': 35}]}}
            project['positions'] = []
            result = json.loads(self.saveProject(json.dumps(project)))
            if not result['ok']:
                return json.dumps(result)
            self.emit_event('project', project=project)
            return json.dumps({'ok': True})
        except Exception as exc:
            return json.dumps({'ok': False, 'error': str(exc)})

    @Slot(str, result=str)
    def openImages(self, directory):
        try:
            runner = self.engine.runner
            with runner.lock:
                selected = runner.working_directory if runner.state['running'] else working_directory_path(directory)
            folder = selected or self.engine.output_dir
            if not folder.is_dir():
                raise ValueError(f'Images directory does not exist: {folder}')
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                raise ValueError(f'Could not open the system file browser for {folder}')
            return json.dumps({'ok': True, 'directory': str(folder)})
        except Exception as exc:
            return json.dumps({'ok': False, 'error': str(exc)})

    @Slot(str, result=str)
    def chooseWorkingDirectory(self, current):
        try:
            directory = QFileDialog.getExistingDirectory(
                self.parent(), 'Choose working directory', current or str(self.engine.output_dir),
                QFileDialog.Option.ShowDirsOnly)
            return json.dumps({'ok': True, 'cancelled': not bool(directory), 'directory': directory})
        except Exception as exc:
            return json.dumps({'ok': False, 'error': str(exc)})

    @Slot(str, result=str)
    def exportProject(self, text):
        try:
            project = self.decode_project(text)
            filename, _ = QFileDialog.getSaveFileName(self.parent(), 'Save Blocks4Mic project',
                str(self.state_dir / 'experiment.enderblocks.json'), 'Blocks4Mic project (*.json)')
            if filename:
                Path(filename).write_text(json.dumps(project, indent=2))
            return json.dumps({'ok':True, 'cancelled':not bool(filename)})
        except Exception as exc:
            return json.dumps({'ok':False, 'error':str(exc)})

    @Slot(result=str)
    def openProject(self):
        try:
            if self.engine.runner.snapshot()['running'] or self.engine.acquisitions.active or self.engine.navigation.snapshot()['running']:
                raise ValueError('Stop the experiment or live view before opening another project')
            filename, _ = QFileDialog.getOpenFileName(self.parent(), 'Open Blocks4Mic project',
                str(self.state_dir), 'Blocks4Mic project (*.json)')
            if filename:
                if Path(filename).stat().st_size > 2_000_000:
                    raise ValueError('Project is larger than 2 MB')
                project = json.loads(Path(filename).read_text())
                self.validate_project(project)
                self.project = project
                self.preview.source.setCurrentIndex(1 if project['source'] == 'simulate' else 0)
                self.emit_event('project', project=project)
            return json.dumps({'ok':True})
        except Exception as exc:
            return json.dumps({'ok':False, 'error':str(exc)})

    @Slot(str, result=str)
    def runProgram(self, text):
        try:
            if len(text) > 2_000_000:
                raise ValueError('Program too large')
            request = json.loads(text)
            program = request.get('program') if isinstance(request, dict) else request
            positions = request.get('positions', []) if isinstance(request, dict) else self.project.get('positions', [])
            status = self.engine.runner.start(program, self.preview.source.currentData(), positions)
            return json.dumps({'ok':True, 'status':status})
        except Exception as exc:
            return json.dumps({'ok':False, 'error':str(exc)})

    @Slot(result=str)
    def readOutputs(self):
        return json.dumps({'ok':True, 'outputs':self.engine.runner.output_values()})

    @Slot(result=str)
    def exportOutputs(self):
        try:
            filename, _ = QFileDialog.getSaveFileName(self.parent(), 'Save Python outputs',
                str(self.state_dir / 'outputs.json'), 'JSON (*.json)')
            if filename:
                Path(filename).write_text(json.dumps(self.engine.runner.output_values(), indent=2))
            return json.dumps({'ok':True})
        except Exception as exc:
            return json.dumps({'ok':False, 'error':str(exc)})

    @Slot(result=str)
    def stopProgram(self):
        self.engine.acquisitions.stop()
        return json.dumps({'ok':True})

    def background(self, kind, operation):
        source = self.preview.source.currentData()
        if self.engine.runner.snapshot()['running']:
            self.emit_event('error', message='Stop the experiment before reading microscope settings')
            return
        def work():
            try:
                result = operation(source)
                self.resultReady.emit(json.dumps({'kind':kind, 'source':source, 'result':result}))
            except Exception as exc:
                self.resultReady.emit(json.dumps({'kind':'error', 'message':str(exc)}))
        self.pool.submit(work)

    @Slot()
    def readDevices(self):
        self.background('devices', self.engine.device_catalog)

    @Slot()
    def readPresets(self):
        self.background('presets', self.engine.channel_catalog)

    @Slot(str, str)
    def activatePreset(self, group, preset):
        self.background('preset_applied', lambda source: self.engine.activate_preset(source, group, preset))

    @Slot()
    def capturePosition(self):
        self.background('position', self.engine.position)


class Window(QMainWindow):
    def __init__(self, state_dir, mm_launcher=None):
        super().__init__()
        state_dir = Path(state_dir)
        state_dir.mkdir(parents=True, exist_ok=True)
        self.setWindowTitle('Blocks programming for Smart Microscopy')
        self.resize(1560, 1000)
        self.engine = BlocksEngine(state_dir / 'images')
        self.preview = CameraPanel(self.engine, self)
        camera_scroll = QScrollArea(self)
        camera_scroll.setWidgetResizable(True)
        camera_scroll.setMinimumWidth(0)
        camera_scroll.setWidget(self.preview)
        self.camera_dock = QDockWidget('Live camera', self)
        self.camera_dock.setWidget(camera_scroll)
        self.camera_dock.setMaximumWidth(self.width() // 3)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.camera_dock)
        self.resizeDocks([self.camera_dock], [self.width() // 4], Qt.Orientation.Horizontal)
        self.view = QWebEngineView(self)
        self.page = EditorPage(self.view)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        self.channel = QWebChannel(self.page)
        self.bridge = Bridge(self.engine, self.preview, state_dir, self, mm_launcher)
        self.channel.registerObject('desktop', self.bridge)
        self.page.setWebChannel(self.channel)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(lambda: self.bridge.emit_event('status', status=self.engine.runner.snapshot(), live=self.engine.acquisitions.active is not None, navigation=self.engine.navigation.snapshot()))
        self.timer.start()
        self.mm_timer = QTimer(self)
        self.mm_timer.setInterval(3000)
        self.mm_timer.timeout.connect(self.bridge.checkMicroManager)
        self.mm_timer.start()
        self.view.setUrl(QUrl.fromLocalFile(str(Path(__file__).parent / 'web/index.html')))
        self.view.loadFinished.connect(lambda ok: print(f'Blocks4Mic editor loaded: {ok}', flush=True, file=sys.stderr))
        self.cleaned = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'camera_dock'):
            self.camera_dock.setMaximumWidth(max(1, self.width() // 3))

    def cleanup(self):
        if self.cleaned:
            return
        self.cleaned = True
        self.timer.stop()
        self.mm_timer.stop()
        self.preview.timer.stop()
        self.engine.close()
        self.bridge.pool.shutdown(wait=False, cancel_futures=True)
        self.bridge.mm_pool.shutdown(wait=False, cancel_futures=True)
        self.bridge.store_pool.shutdown(wait=False, cancel_futures=True)

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)
