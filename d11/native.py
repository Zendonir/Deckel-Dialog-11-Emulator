"""Loads the native library with the CPU cores (68000/68020, 6809, Z8002).

native/lib/ holds the library. A Windows x64 DLL is part of the repository;
on other systems it is built with the C/C++ compiler at the first start and
again when the sources change.
"""
import ctypes
import pathlib
import sys

NATIVE = pathlib.Path(__file__).resolve().parents[1] / 'native'


def _load():
    sys.path.insert(0, str(NATIVE))
    try:
        import build
    finally:
        sys.path.pop(0)
    path = build.LIB / build.lib_name()
    if not (NATIVE / 'm68k').is_dir():           # installed by the setup, without sources
        return ctypes.CDLL(str(path))
    stamp = path.with_suffix('.id')
    if not path.exists() or not stamp.exists() or stamp.read_text().strip() != build.source_id():
        try:
            path = build.build()
        except (RuntimeError, OSError) as e:
            raise SystemExit(f'Native library {path.name} is missing or outdated and cannot be built.\n{e}')
    return ctypes.CDLL(str(path))


lib = _load()


def declare(signatures):
    """{name: (result type, [argument types])}"""
    for name, (res, args) in signatures.items():
        f = getattr(lib, name)
        f.restype, f.argtypes = res, args
