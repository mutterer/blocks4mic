"""Preview bounds use each frame's Micro-Manager calibration, not live objective state."""
import pytest
import numpy as np
import os
from pathlib import Path
import subprocess
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QCoreApplication, QEvent
from enderblocks.preview import Preview
from enderblocks.runtime import BlocksEngine
from test_calibration import ObjectiveCore


def exercise_preview(tmp_path):
    app = QApplication.instance() or QApplication([])
    engine = BlocksEngine(tmp_path)
    engine.core = ObjectiveCore()
    preview = Preview(engine)
    preview.resize(400,600)
    preview.show()
    app.processEvents()
    try:
        low = engine.execute('snap', {'exposure':25}, None)
        preview.refresh()
        assert preview.exposure.value() == 25
        assert preview.stage_coordinates
        assert preview.axes.get_xlim() == (-12,52)
        assert preview.axes.get_ylim() == (62,-2)
        assert 'FOV 64.00 × 64.00 µm' in preview.info.text()
        engine.core.set_config('Objective','20x')
        preview.refresh()
        assert preview.axes.get_xlim() == (-12,52)  # Existing pixels retain their scale.
        engine.execute('snap', {}, None)
        preview.refresh()
        assert preview.axes.get_xlim() == (4,36)
        assert preview.axes.get_ylim() == (46,14)
        assert 'FOV 32.00 × 32.00 µm' in preview.info.text()
        engine.execute('preview', {}, low)
        preview.refresh()
        assert preview.axes.get_xlim() == (-12,52)
        engine.core.get_pixel_size_affine = lambda:[0]*6
        frame = engine.execute('snap', {}, None)
        preview.refresh()
        assert not preview.stage_coordinates
        assert preview.axes.get_xlabel() == 'Image X offset from center (µm)'
        assert preview.axes.get_xlim() == (-16,16)
        assert preview.axes.get_ylim() == (16,-16)
        assert tuple(preview.pixel_to_axes.transform((31.5,31.5))) == (0,0)
        engine.core.set_config('Objective','10x')
        engine.execute('snap', {}, None)
        preview.refresh()
        assert preview.axes.get_xlim() == (-32,32)
        assert tuple(preview.pixel_to_axes.transform((31.5,31.5))) == (0,0)
        with pytest.raises(ValueError,match='Micro-Manager'):
            engine.navigation.start('snap',20,30,frame['image_id'])
        engine.core.get_pixel_size_um = lambda:0
        engine.execute('snap', {}, None)
        preview.refresh()
        assert not preview.stage_coordinates
        assert preview.axes.get_xlabel() == 'Image X (pixels)'
        assert preview.axes.get_xlim() == (-.5,63.5)
        engine.store(np.arange(12).reshape(3,2,2,1,1), {'axes':'XYCZT'})
        preview.refresh()
        assert preview.frame_shape == (2,3)
        assert preview.artist.get_array().shape == (2,3)
        assert preview.axes.get_xlim() == (-.5,2.5)
        assert 'XYCZT' in preview.info.text()
    finally:
        preview.timer.stop()
        preview.close()
        engine.close()
        preview.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


def test_preview_objective_fov_and_safe_scalar_fallback(tmp_path):
    # Keep QApplication alive outside the exercise's widget/Matplotlib lifetime.
    code = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from PySide6.QtWidgets import QApplication
app = QApplication([])
from test_calibration_preview import exercise_preview
exercise_preview(Path(sys.argv[2]))
print('Micro-Manager preview calibration passed', flush=True)
'''
    result = subprocess.run([sys.executable,'-c',code,str(Path(__file__).parent),str(tmp_path)],
        env=dict(os.environ,QT_QPA_PLATFORM='offscreen'),capture_output=True,text=True,timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Micro-Manager preview calibration passed' in result.stdout
