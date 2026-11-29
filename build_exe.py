"""Run on Windows with Python 3.11 and requirements-build.txt installed."""
from pathlib import Path
import subprocess
import sys
from importlib.metadata import distributions

root=Path(__file__).resolve().parent
notices=root/'build/THIRD_PARTY_LICENSES'
notices.mkdir(parents=True,exist_ok=True)
for dist in distributions():
    name=dist.metadata.get('Name','unknown')
    for file in dist.files or []:
        if '.dist-info/' in str(file).replace('\\','/') and any(word in file.name.lower() for word in ('license','copying','notice')):
            source=Path(dist.locate_file(file))
            if source.is_file():
                target=notices/name/file.name
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(source.read_bytes())
command=[sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile',
         '--name','PvZ-Last-Stand-Bot','--collect-all','rapidocr_onnxruntime',
         '--copy-metadata','rapidocr_onnxruntime','--add-data','assets;assets',
         '--add-data','strategy;strategy','--add-data','ASSETS_NOTICE.md;.',
         '--add-data','build/THIRD_PARTY_LICENSES;THIRD_PARTY_LICENSES',
         'launcher.py']
subprocess.run(command,cwd=root,check=True)
