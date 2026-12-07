"""Exercise Qt preview rendering and live controls without a display server."""
import os
import subprocess
import sys


def test_qt_live_preview_offscreen():
    code = '''
import tempfile, time
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from enderblocks.engine import Engine
from enderblocks.preview import Preview
from enderblocks.imaging import png_bytes
app = QApplication([])
with tempfile.TemporaryDirectory() as folder:
    engine = Engine(folder)
    preview = Preview(engine)
    preview.resize(400, 600)
    preview.show()
    preview.source.setCurrentIndex(1)
    preview.interval.setValue(.05)
    preview.start_live()
    deadline = time.monotonic()+5
    while time.monotonic() < deadline and preview.artist is None:
        app.processEvents()
        time.sleep(.02)
    assert preview.artist is not None
    engine.store(__import__('numpy').zeros((20, 40)), {
        'stage': {'x_um': 100, 'y_um': 200},
        'pixel_to_stage': {'xx': 0, 'xy': -.5, 'yx': .25, 'yy': 0}})
    preview.refresh()
    assert preview.axes.get_xlim() == (95, 105)
    assert preview.axes.get_ylim() == (205, 195)
    assert preview.axes.get_xlabel() == 'Stage X (µm)'
    assert 'float64' in preview.info.text()
    assert not QImage.fromData(png_bytes(engine.preview_snapshot()[1])).isNull()
    engine.acquisitions.stop()
    deadline = time.monotonic()+3
    while time.monotonic() < deadline and preview.job_id:
        app.processEvents()
        time.sleep(.02)
    assert preview.job_id is None
    import numpy as np
    color = np.zeros((20, 40, 3), dtype=np.uint16)
    color[3:10, 4:12, 2] = 1000
    engine.store(color)
    preview.refresh()
    assert preview.artist.get_array().shape == (20, 40)
    assert not QImage.fromData(png_bytes(color)).isNull()
    engine.close()
    preview.close()
print('Qt live preview passed')
'''
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', GSETTINGS_SCHEMA_DIR='/usr/share/glib-2.0/schemas')
    completed = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=15)
    assert completed.returncode == 0, completed.stdout+completed.stderr
    assert 'Qt live preview passed' in completed.stdout
