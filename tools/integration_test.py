"""Exercise the Maven-built plugin inside a separate Fiji test JVM."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--fiji', type=Path, default=os.environ.get('FIJI_HOME'))
parser.add_argument('--gui', action='store_true')
parser.add_argument('--jar', type=Path, default=root / 'target/Blocks4Mic_Appose.jar')
args = parser.parse_args()
if not args.fiji:
    parser.error('Provide --fiji /path/to/Fiji or set FIJI_HOME')
fiji = args.fiji.resolve()
if not args.jar.is_file() or not (root / 'target/test-classes').is_dir():
    parser.error('Run mvn verify first')
java = next((fiji / 'java').glob('**/bin/java'), None) or shutil.which('java')
patcher = next((fiji / 'jars').glob('ij1-patcher-*.jar'), None)
if not java or not patcher:
    parser.error('Fiji must provide Java and ij1-patcher')
with tempfile.TemporaryDirectory(prefix='blocks4mic-appose-check-') as state:
    command = [str(java), '--add-opens=java.base/java.lang=ALL-UNNAMED',
               f'-javaagent:{patcher}=init', f'-Dblocks4mic.state={state}',
               '-Dblocks4mic.offscreen=true', '-cp',
               os.pathsep.join([str(root / 'target/test-classes'), str(args.jar.resolve()),
                                str(fiji / 'jars/*')]), 'org.blocks4mic.IntegrationTest']
    if args.gui:
        command.append('gui')
    else:
        command.insert(3, '-Djava.awt.headless=true')
    subprocess.run(command, check=True, timeout=900)
