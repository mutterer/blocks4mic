"""Live acquisition controls and a continually refreshed scientific image view."""
import math
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                              QComboBox, QDoubleSpinBox)
from .imaging import display_image
from .camera import intensity_image
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.transforms import Affine2D


class Preview(QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.job_id = None
        self.last_key = None
        self.artist = None
        layout = QVBoxLayout(self)
        self.figure = Figure(layout='tight')
        self.image = FigureCanvasQTAgg(self.figure)
        self.image.setMinimumSize(240, 240)
        self.axes = self.figure.add_subplot(111)
        self.axes.set_title('Acquire an image or start live preview')
        layout.addWidget(self.image, 1)
        self.info = QLabel('Display uses auto contrast; stored pixels are unchanged.')
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.source = QComboBox()
        self.source.addItem('Micro-Manager camera', 'snap')
        self.source.addItem('Simulated camera', 'simulate')
        layout.addWidget(self.source)
        row = QHBoxLayout()
        row.addWidget(QLabel('Exposure (ms)'))
        self.exposure = QDoubleSpinBox()
        self.exposure.setRange(.001, 60000)
        self.exposure.setDecimals(3)
        self.exposure.setValue(50)
        row.addWidget(self.exposure)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel('Interval (s)'))
        self.interval = QDoubleSpinBox()
        self.interval.setRange(.02, 86400)
        self.interval.setValue(.5)
        row.addWidget(self.interval)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.start_button = QPushButton('Start live')
        self.stop_button = QPushButton('Stop acquisition')
        self.start_button.clicked.connect(self.start_live)
        self.stop_button.clicked.connect(lambda: self.engine.acquisitions.stop())
        row.addWidget(self.start_button)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.status = QLabel('Idle')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def start_live(self):
        try:
            result = self.engine.acquisitions.start({'source': self.source.currentData(), 'frames': 0,
                'exposure': self.exposure.value(), 'interval': self.interval.value(), 'save': False})
            self.job_id = result['job_id']
            self.status.setText('Starting live acquisition…')
        except Exception as exc:
            self.status.setText(str(exc))

    def refresh(self):
        if self.job_id:
            event = self.engine.acquisitions.next(self.job_id)
            if event['kind'] == 'status' and event['payload']['status'] in ('completed', 'cancelled', 'error'):
                self.status.setText(event['payload']['error'] or event['payload']['status'])
                self.job_id = None
        status = self.engine.acquisitions.status()
        running = status['status'] != 'idle'
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        if running:
            self.status.setText(f"{status['status']} · {status['frames']} frames")
        snapshot = self.engine.preview_snapshot()
        if snapshot and snapshot[0] != self.last_key:
            self.last_key, image, metadata = snapshot
            # Resume live with the exposure of the displayed acquisition,
            # rather than silently reverting to the panel's startup default.
            exposure = metadata.get('exposure_ms')
            if self.job_id is None and metadata.get('source') in ('Micro-Manager', 'simulation'):
                if isinstance(exposure, (int, float)) and math.isfinite(exposure) and exposure > 0:
                    self.exposure.setValue(exposure)
            pixels, low, high = display_image(intensity_image(image))
            self.axes.clear()
            height, width = (image.shape[1], image.shape[0]) if image.ndim == 5 else image.shape[:2]
            stage = metadata.get('stage', {})
            matrix = metadata.get('pixel_to_stage')
            calibrated = bool(matrix) and all(
                isinstance(stage.get(axis), (int, float)) and math.isfinite(stage[axis])
                for axis in ('x_um', 'y_um'))
            self.stage_coordinates = calibrated
            size = metadata.get('pixel_size_um')
            has_size = isinstance(size, (int, float)) and math.isfinite(size) and size > 0
            if calibrated:
                # Pixel centers and the acquisition stage position share the image center.
                transform = Affine2D.from_values(
                    matrix['xx'], matrix['yx'], matrix['xy'], matrix['yy'],
                    stage['x_um'] - matrix['xx']*(width-1)/2 - matrix['xy']*(height-1)/2,
                    stage['y_um'] - matrix['yx']*(width-1)/2 - matrix['yy']*(height-1)/2)
            else:
                transform = Affine2D().scale(size if has_size else 1.)
                if has_size:
                    # A missing objective-specific affine must not move the
                    # displayed origin from the image center to its corner.
                    # These remain relative image axes, not stage directions.
                    transform.translate(-size*(width-1)/2, -size*(height-1)/2)
            self.pixel_to_axes = transform
            self.frame_shape = (height, width)
            self.frame_metadata = metadata
            self.artist = self.axes.imshow(pixels, cmap='viridis', vmin=0, vmax=255,
                origin='upper', extent=(-.5, width-.5, height-.5, -.5),
                transform=transform + self.axes.transData)
            corners = transform.transform([[-.5, -.5], [width-.5, -.5],
                                           [-.5, height-.5], [width-.5, height-.5]])
            self.axes.set_xlim(corners[:, 0].min(), corners[:, 0].max())
            # Image convention: Y increases downwards, including stage axes.
            self.axes.set_ylim(corners[:, 1].max(), corners[:, 1].min())
            unit = 'µm' if has_size else 'pixels'
            self.axes.set_xlabel('Stage X (µm)' if calibrated else
                                 'Image X offset from center (µm)' if has_size else f'Image X ({unit})')
            self.axes.set_ylabel('Stage Y (µm)' if calibrated else
                                 'Image Y offset from center (µm)' if has_size else f'Image Y ({unit})')
            self.axes.set_title('Acquisition stage coordinates' if calibrated else
                                'Stage orientation unavailable' if has_size else 'Calibrate pixel size in Micro-Manager')
            self.image.draw_idle()
            field = metadata.get('field_of_view_um')
            dimensions = (f'\nFOV {field["width"]:.2f} × {field["height"]:.2f} µm'
                          if field else '')
            self.info.setText(f'{width} × {height} · {image.dtype}' + (f' · XYCZT {image.shape}' if image.ndim == 5 else '') + '\n'
                              f'Display range {low:.1f}–{high:.1f} · {metadata.get("source", "Python")}{dimensions}')
