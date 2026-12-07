from pathlib import Path
import os
import sys

SOURCE = Path(__file__).resolve().parents[1] / "src/main/python"
sys.path.insert(0, str(SOURCE))
os.environ["PYTHONPATH"] = str(SOURCE) + os.pathsep + os.environ.get("PYTHONPATH", "")
