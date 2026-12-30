#!/usr/bin/env python3
"""Builds the native part (CPU cores) as one shared library.

    python native/build.py            for this computer -> native/lib/
    python native/build.py --windows  Windows x64 DLL with MinGW-w64

Needs a C and a C++ compiler (gcc/g++ or clang/clang++); CC and CXX are used
if set. The emulator calls build() by itself when no library fits.
"""
import hashlib
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
LIB = HERE / 'lib'
C_FILES = ['m68k/boards.c', 'm68k/m68kcpu.c', 'm68k/m68kdasm.c', 'm68k/m6809.c']
CXX_FILES = ['z8000/bridge.cpp', 'z8000/z8000.cpp', 'z8000/z8000dasm.cpp']


def machine():
    m = platform.machine().lower()
    return {'amd64': 'x86_64', 'arm64': 'aarch64'}.get(m, m)


def lib_name(system=None, arch=None):
    system = system or platform.system()
    ext = {'Windows': 'dll', 'Darwin': 'dylib'}.get(system, 'so')
    return f'd11native-{system.lower()}-{arch or machine()}.{ext}'


def source_id():
    """Hash of all sources; stored next to the library to detect old builds."""
    h = hashlib.sha256()
    for p in sorted(list((HERE / 'm68k').rglob('*')) + list((HERE / 'z8000').rglob('*'))):
        if p.is_file():
            h.update(p.relative_to(HERE).as_posix().encode() + b'\0')
            h.update(p.read_bytes().replace(b'\r\n', b'\n'))
    return h.hexdigest()


def compiler(names, env):
    for n in ([os.environ[env]] if os.environ.get(env) else []) + names:
        if shutil.which(n):
            return n
    raise RuntimeError('No C/C++ compiler found. Linux: sudo apt install g++ (or the package of your '
                       'distribution); macOS: xcode-select --install; Windows: MinGW-w64.')


def build(windows=False, quiet=False):
    windows = windows or platform.system() == 'Windows'
    host_cc = compiler(['gcc', 'cc', 'clang'], 'CC')
    if windows and platform.system() != 'Windows':
        cc, cxx = 'x86_64-w64-mingw32-gcc-posix', 'x86_64-w64-mingw32-g++-posix'
        target = LIB / lib_name('Windows', 'x86_64')
    else:
        cc, cxx = host_cc, compiler(['g++', 'c++', 'clang++'], 'CXX')
        target = LIB / lib_name()
    LIB.mkdir(exist_ok=True)

    def run(*cmd):
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f'{cmd[0]} failed:\n{r.stderr[-3000:]}')
    if not quiet:
        print(f'Building {target.name} ...', file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        gen = tmp / 'm68kmake.exe'          # generator of the 68000 opcode table
        run(host_cc, '-O1', '-w', HERE / 'm68k/m68kmake.c', '-o', gen)
        run(gen, tmp, HERE / 'm68k/m68k_in.c')
        pic = [f'-ffile-prefix-map={HERE}/=', *([] if windows else ['-fPIC'])]
        jobs = [(cc, '-O2', '-w', *pic, '-I', tmp, '-I', HERE / 'm68k', '-c', f)
                for f in [HERE / c for c in C_FILES] + [tmp / 'm68kops.c']]
        jobs += [(cxx, '-std=c++17', '-O2', '-w', *pic, '-I', HERE / 'z8000', '-c', HERE / f) for f in CXX_FILES]
        objects = [tmp / f'{i}.o' for i in range(len(jobs))]
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            list(pool.map(lambda j: run(*j[0], '-o', j[1]), zip(jobs, objects)))
        out = tmp / target.name
        extra = ['-static', '-s', '-Wl,--export-all-symbols'] if windows else []
        run(cxx, '-shared', *extra, *objects, '-o', out)
        part = target.with_suffix(target.suffix + '.new')
        shutil.copyfile(out, part)
        os.replace(part, target)
    target.with_suffix('.id').write_text(source_id() + '\n', encoding='ascii')
    return target


if __name__ == '__main__':
    print(build(windows='--windows' in sys.argv[1:]))
