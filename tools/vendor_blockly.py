"""After npm ci in blockly-runtime, refresh the bundled offline editor assets."""
import json
from pathlib import Path
import shutil

root = Path(__file__).resolve().parent.parent
source = root / 'blockly-runtime/node_modules/blockly'
target = root / 'src/main/python/enderblocks/web/vendor'
target.mkdir(parents=True, exist_ok=True)
(target / 'msg').mkdir(exist_ok=True)
shutil.copy(source / 'blockly_compressed.js', target)
shutil.copy(source / 'msg/en.js', target / 'msg')
shutil.copy(source / 'LICENSE', target / 'BLOCKLY-LICENSE')
shutil.copytree(source / 'media', target / 'media', dirs_exist_ok=True)
(target / 'VERSION').write_text(json.loads((source / 'package.json').read_text())['version']+'\n')
