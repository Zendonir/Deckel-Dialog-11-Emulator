"""Builds the Windows setup, on Linux or Windows: python installer/build.py

Needs NSIS 3 (makensis; Linux: sudo apt install nsis) and once the internet for the
official Python package from nuget.org. Result: build/Dialog-11-Emulator_<version>_Setup.exe
"""
import hashlib
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = ROOT / 'build'
PYTHON = '3.13.17'
PYTHON_SHA256 = 'dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5'
URL = f'https://api.nuget.org/v3-flatcontainer/python/{PYTHON}/python.{PYTHON}.nupkg'
DLLS = ('_bz2.pyd', '_ctypes.pyd', '_lzma.pyd', '_multiprocessing.pyd', '_queue.pyd', '_socket.pyd', 'libffi-8.dll',
        'select.pyd', 'unicodedata.pyd')
NOT_NEEDED = ('ensurepip', 'idlelib', 'lib2to3', 'pydoc_data', 'site-packages', 'sqlite3', 'test', 'tkinter',
              'turtledemo', 'venv')


def python_package():
    p = BUILD / f'python.{PYTHON}.nupkg'
    if not p.exists():
        print('Loading', URL)
        with urllib.request.urlopen(URL) as r:
            p.write_bytes(r.read())
    if hashlib.sha256(p.read_bytes()).hexdigest() != PYTHON_SHA256:
        p.unlink()
        raise SystemExit('Python package: wrong checksum')
    return p


def wanted(name):
    parts = name.split('/')
    if parts[0] == 'DLLs':
        return parts[-1] in DLLS
    if parts[0] == 'Lib':
        return parts[1] not in NOT_NEEDED and '__pycache__' not in parts
    return len(parts) == 1 and (name.endswith('.dll') or name in ('python.exe', 'LICENSE.txt'))


def stage(target):
    """All files as they are installed."""
    if target.exists():
        shutil.rmtree(target)
    with zipfile.ZipFile(python_package()) as z:
        for i in z.infolist():
            name = i.filename[6:]
            if i.filename.startswith('tools/') and not i.is_dir() and wanted(name):
                f = target / 'python' / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(z.read(i))
    # own search path only: other Python versions on the computer do not matter
    short = 'python' + ''.join(PYTHON.split('.')[:2])
    (target / 'python' / f'{short}._pth').write_text('Lib\nDLLs\n..\n')
    shutil.copytree(ROOT / 'd11', target / 'd11', ignore=shutil.ignore_patterns('__pycache__'))
    (target / 'native' / 'lib').mkdir(parents=True)
    shutil.copy(ROOT / 'native' / 'build.py', target / 'native')
    shutil.copy(ROOT / 'native' / 'lib' / 'd11native-windows-x86_64.dll', target / 'native' / 'lib')
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'README.md'):
        text = (ROOT / name).read_text(encoding='utf-8')
        if name == 'README.md':                  # both languages in one text without the pictures
            text += '\n\n' + (ROOT / 'README.en.md').read_text(encoding='utf-8')
            text = re.sub(r'\n *!\[.*\n', '', text)
        (target / f'{Path(name).stem}.txt').write_text(text, encoding='utf-8-sig', newline='\r\n')
    (target / 'installed.txt').write_text('Marks the installed version; the data is in %LOCALAPPDATA%\\Dialog 11 Emulator.\r\n')


def main():
    sys.path.insert(0, str(ROOT / 'native'))
    import build as native
    stamp = native.LIB / 'd11native-windows-x86_64.id'
    if stamp.read_text().strip() != native.source_id():
        raise SystemExit('The Windows DLL is older than its sources: python native/build.py --windows')
    version = (ROOT / 'd11' / '__init__.py').read_text().split('__version__ = "')[1].split('"')[0]
    BUILD.mkdir(exist_ok=True)
    files, out = BUILD / 'setup', BUILD / f'Dialog-11-Emulator_{version}_Setup.exe'
    stage(files)
    subprocess.run(['makensis', '-V2', f'-DVERSION={version}', f'-DFILES={files}', f'-DOUT={out}',
                    str(HERE / 'setup.nsi')], check=True)
    print(out, f'{out.stat().st_size / 1e6:.1f} MB', hashlib.sha256(out.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
