"""Installs the Windows driver behind the emulator's own COM port (usb_com.py).

usbip-win2 (https://github.com/vadimgrn/usbip-win2, BSD-2-Clause), driver files signed by
Microsoft. The unchanged setup of the project is loaded from GitHub, compared with the checksum
below and started; Windows asks for administrator rights once.
"""
import hashlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import usb_com

VERSION = '0.9.8.1'
SHA256 = '38cad6d4432b52d5bb9409d9ad03b72fdffc4ada4cd3a48fbeca1a2752a8518a'
URL = f'https://github.com/vadimgrn/usbip-win2/releases/download/v.{VERSION}/USBip-{VERSION}-x64.exe'
OPTIONS = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /COMPONENTS="main,client" /TASKS="vcredist"'


def load(folder, url=URL, checksum=SHA256):
    """The checked setup file. curl is part of Windows 10 and newer."""
    target = Path(folder) / 'USBip-setup.exe'
    r = subprocess.run(['curl', '-fsSL', '--retry', '2', '-o', str(target), url], capture_output=True, text=True,
                       errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if r.returncode or not target.exists():
        raise OSError(f'Treiber nicht geladen / driver not loaded: {r.stderr.strip() or r.returncode}')
    if hashlib.sha256(target.read_bytes()).hexdigest() != checksum:
        target.unlink()
        raise OSError('Treiber: falsche Prüfsumme / wrong checksum')
    return target


def run_as_administrator(program, options):
    """Starts a program with administrator rights, waits, returns its exit code."""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('mask', w.ULONG), ('window', w.HWND), ('verb', w.LPCWSTR), ('file', w.LPCWSTR),
                    ('options', w.LPCWSTR), ('folder', w.LPCWSTR), ('show', ctypes.c_int), ('app', w.HINSTANCE),
                    ('list', w.LPVOID), ('cls', w.LPCWSTR), ('key', w.HKEY), ('hot', w.DWORD), ('icon', w.HANDLE),
                    ('process', w.HANDLE)]
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    k.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k.GetExitCodeProcess.argtypes = [w.HANDLE, w.LPDWORD]
    k.CloseHandle.argtypes = [w.HANDLE]
    i = Info(size=ctypes.sizeof(Info), mask=0x40, verb='runas', file=str(program), options=options, show=1)
    if not shell.ShellExecuteExW(ctypes.byref(i)):
        error = ctypes.get_last_error()
        raise OSError('abgebrochen / cancelled' if error == 1223 else ctypes.FormatError(error))
    code = w.DWORD()
    k.WaitForSingleObject(i.process, 0xffffffff)
    k.GetExitCodeProcess(i.process, ctypes.byref(code))
    k.CloseHandle(i.process)
    return code.value


def install():
    if sys.platform != 'win32':
        raise OSError('nur unter Windows / Windows only')
    if usb_com.available():
        return
    with tempfile.TemporaryDirectory(prefix='d11-') as folder:
        code = run_as_administrator(load(folder), OPTIONS)
    for _ in range(20):
        if usb_com.available():
            return
        time.sleep(.5)
    raise OSError(f'Treiber ist installiert, aber nicht bereit: Windows neu starten / restart Windows (code {code})'
                  if not code else f'Treiber nicht installiert / driver not installed (code {code})')
