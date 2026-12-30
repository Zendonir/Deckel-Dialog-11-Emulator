"""The serial port "device 1" of the control, connected to programs on this computer.

    com          Windows: a COM port of its own (usb_com.py), needs the driver of com_driver.py
    pty          Linux, macOS: a virtual serial port, the name is data/serial
    COM10        Windows: one end of a virtual port pair (for example SerialLoom);
                 the other program opens the other end
    8124         TCP connection on this computer

Only for programs, not for a cable to a real machine.
"""
import collections
import os
import socket
import sys

from . import state, usb_com
from .system import SLICE_SECONDS


class Tcp:
    """One client; 8N1, no telnet protocol."""

    def __init__(self, port, host='127.0.0.1'):
        self.server = socket.create_server((host, port))
        self.server.setblocking(False)
        self.name = f'TCP {host}:{self.server.getsockname()[1]}'
        self.client = None

    def exchange(self, out):
        """Sends from the bytearray `out`, returns what arrived."""
        try:
            client, _ = self.server.accept()
            self._drop()
            client.setblocking(False)
            self.client = client
        except BlockingIOError:
            pass
        if self.client is None:
            out.clear()
            return b''
        try:
            if out:
                del out[:self.client.send(out)]
            data = self.client.recv(4096)
            if not data:
                self._drop()
            return data
        except BlockingIOError:
            return b''
        except OSError:
            self._drop()
            return b''

    def _drop(self):
        if self.client:
            self.client.close()
        self.client = None

    def close(self):
        self._drop()
        self.server.close()


class Pty:
    """Virtual serial port of Linux and macOS."""

    def __init__(self):
        import tty
        self.fd, self.other = os.openpty()               # `other` stays open: programs may come and go
        tty.setraw(self.other)
        os.set_blocking(self.fd, False)
        state.DATA.mkdir(exist_ok=True)
        self.link = state.DATA / 'serial'
        self.link.unlink(missing_ok=True)
        self.link.symlink_to(os.ttyname(self.other))
        self.name = f'{self.link} ({os.ttyname(self.other)})'

    def exchange(self, out):
        try:
            if out:
                del out[:os.write(self.fd, out)]
        except BlockingIOError:
            out.clear()                                  # nobody reads
        try:
            return os.read(self.fd, 4096)
        except BlockingIOError:
            return b''

    def close(self):
        self.link.unlink(missing_ok=True)
        os.close(self.fd)
        os.close(self.other)


class WindowsCom:
    """One end of a virtual port pair, 8N1 without handshake."""

    def __init__(self, name, baud):
        import ctypes
        from ctypes import wintypes as w
        self.c = ctypes
        k = self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateFileW.restype = w.HANDLE
        k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
        for f in (k.ReadFile, k.WriteFile):
            f.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, w.LPDWORD, w.LPVOID]
        k.BuildCommDCBW.argtypes = [w.LPCWSTR, w.LPVOID]
        for f in (k.GetCommState, k.SetCommState, k.SetCommTimeouts):
            f.argtypes = [w.HANDLE, w.LPVOID]
        k.CloseHandle.argtypes = [w.HANDLE]
        self.name, self.done = name, w.DWORD()
        self.handle = k.CreateFileW('\\\\.\\' + name, 0xc0000000, 0, None, 3, 0, None)
        if self.handle == w.HANDLE(-1).value:
            raise OSError(f'{name}: {ctypes.FormatError(ctypes.get_last_error())}')
        dcb = ctypes.create_string_buffer(28)            # struct DCB
        dcb[0] = 28
        timeouts = (w.DWORD * 5)(0xffffffff, 0, 0, 0, 20)         # reading returns at once, writing after 20 ms
        self._ok(k.GetCommState(self.handle, dcb))
        self._ok(k.BuildCommDCBW(f'baud={baud} parity=n data=8 stop=1 xon=off octs=off odsr=off dtr=on rts=on', dcb))
        self._ok(k.SetCommState(self.handle, dcb))
        self._ok(k.SetCommTimeouts(self.handle, timeouts))
        self.buffer = ctypes.create_string_buffer(4096)

    def _ok(self, result):
        if not result:
            error = self.c.FormatError(self.c.get_last_error())
            self.close()
            raise OSError(f'{self.name}: {error}')

    def exchange(self, out):
        if out:
            self.k.WriteFile(self.handle, bytes(out), len(out), self.c.byref(self.done), None)
            out.clear()                                  # what nobody takes is lost, as on a cable
        self.done.value = 0
        self.k.ReadFile(self.handle, self.buffer, len(self.buffer), self.c.byref(self.done), None)
        return self.buffer.raw[:self.done.value]

    def close(self):
        self.k.CloseHandle(self.handle)


def open_line(name, baud):
    if str(name).isdigit():
        return Tcp(int(name))
    if name.lower() == 'com':
        return usb_com.Line()
    if name.lower() == 'pty':
        if sys.platform == 'win32':
            raise ValueError('pty: nur Linux/macOS; unter Windows den COM-Anschluss eines virtuellen Paares angeben')
        return Pty()
    if name.upper().startswith('COM') and sys.platform == 'win32':
        return WindowsCom(name.upper(), baud)
    raise ValueError(f'--serial {name}: com oder COM<n> (Windows), pty (Linux) oder TCP-Port')


class SerialPort:
    """Connects a line with the control, at the pace of the baud rate.
    service() is called by the emulator; returns after how many slices it wants to be called again."""

    def __init__(self, system, name, baud=9600):
        self.line = open_line(name, baud)
        self.channel = system.nsi.duart1.a
        self.gap = 10 / baud / SLICE_SECONDS             # slices per character
        self.due = 0.0
        self.inbox, self.outbox = collections.deque(), bytearray()
        self.channel.sink = self.outbox.append
        self.channel.tx_char_time_override = 10 / baud
        self.looked = -1

    @property
    def name(self):
        return self.line.name

    def service(self, system):
        now = system.slice
        if now >= self.looked + 16:                      # every 4 ms
            self.looked = now
            self.inbox.extend(self.line.exchange(self.outbox))
        if self.inbox and now >= self.due and not self.channel.rx:
            self.channel.receive(self.inbox.popleft())
            self.due = max(self.due, now - 1) + self.gap
        return max(1, int(self.gap)) if self.inbox else 16

    def close(self):
        self.channel.sink = self.channel.tx_char_time_override = None
        self.line.close()
