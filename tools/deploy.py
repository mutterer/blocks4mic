"""Explicitly deploy one JAR; Maven builds never modify Fiji installations."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('plugins', type=Path, help='Destination Fiji plugins directory')
args = parser.parse_args()
jar = root / 'target/Blocks4Mic_Appose.jar'
if not jar.is_file():
    parser.error('Run mvn verify first')
with ZipFile(jar) as archive:
    if 'blocks4mic-payload.zip' not in archive.namelist():
        parser.error('The JAR is missing its Python payload')
destination = args.plugins.resolve()
installed = destination / jar.name
legacy = destination / 'Blocks4Mic_Appose'
if legacy.exists() and (not legacy.is_dir() or not (legacy / 'python/enderblocks/app.py').is_file()):
    parser.error(f'Unrecognized legacy directory; leaving it untouched: {legacy}')
existing = [p for p in [installed, legacy] if p.exists()]
if existing:
    cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    backups = cache / 'blocks4mic-appose/deployment-backups'
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ') + '.zip')
    with ZipFile(backup, 'w', ZIP_DEFLATED) as archive:
        for item in existing:
            for file in item.rglob('*') if item.is_dir() else [item]:
                if file.is_file():
                    archive.write(file, file.relative_to(destination))
    print('Previous deployment:', backup)
destination.mkdir(parents=True, exist_ok=True)
temporary = installed.with_suffix('.jar.new')
shutil.copy2(jar, temporary)
temporary.replace(installed)
if legacy.exists():
    shutil.rmtree(legacy)
print('Deployed:', installed)
