"""A COM port of its own for Windows: a USB serial adapter made of software.

    program -> COM<n> -> usbser.sys (part of Windows) -> usbip-win2 (virtual USB socket) -> this file

The emulator offers the adapter as a USB/IP device on 127.0.0.1 and asks the driver usbip-win2
(com_driver.py) to plug it in. The port exists while the emulator program runs. The way and the
descriptors follow SerialLoom (MIT, see THIRD_PARTY_NOTICES.md). USB IDs: the shared pair for
CDC-ACM devices of V-USB, told apart by the names below.
"""
import collections
import socket
import struct
import threading
import time

VID, PID = 0x16c0, 0x05e1
MAKER, PRODUCT, SERIAL = 'zendonir.github.io', 'Dialog 11 Emulator COM', 'D11EMULATOR'
BUSID = '1-1'
DEVICE = struct.pack('<BBHBBBBHHHBBBB', 18, 1, 0x200, 0xef, 2, 1, 64, VID, PID, 0x100, 1, 2, 3, 1)
_PARTS = bytes((8, 11, 0, 2, 2, 2, 1, 0,                # interfaces 0 and 1 are one serial port
                9, 4, 0, 0, 1, 2, 2, 1, 0, 5, 0x24, 0, 0x10, 1, 5, 0x24, 1, 0, 1, 4, 0x24, 2, 2, 5, 0x24, 6, 0, 1,
                7, 5, 0x83, 3, 16, 0, 16,               # endpoint 3 in: line state
                9, 4, 1, 0, 2, 10, 0, 0, 0,
                7, 5, 0x01, 2, 64, 0, 0, 7, 5, 0x82, 2, 64, 0, 0))      # 1 out, 2 in: data
CONFIG = struct.pack('<BBHBBBBB', 9, 2, 9 + len(_PARTS), 2, 1, 0, 0x80, 50) + _PARTS
STALL, UNLINKED = -32, -104
LIMIT = 1 << 18


def text_descriptor(text):
    data = text.encode('utf-16-le')
    return bytes((len(data) + 2, 3)) + data


class Device:
    """The adapter: answers the USB requests of one connected host."""

    def __init__(self):
        self.lock = threading.RLock()
        self.line = struct.pack('<IBBB', 9600, 0, 0, 8)          # what the program chose; no effect
        self.received = bytearray()                              # from the program
        self.present = False                                     # the control is switched on (DSR, DCD)
        self.host = None
        self._reset()

    def _reset(self):
        self.waiting = bytearray()                               # for the program
        self.reads, self.notices = collections.deque(), collections.deque()     # open requests
        self.last_read = None                                    # sequence number, data
        self.last_notice = self.told = None
        self.configured = 0
        self.open = False                                        # a program has the port open

    # -- side of the emulator --
    def write(self, data):
        with self.lock:
            if self.open and len(self.waiting) < LIMIT:          # nobody listens: lost, as on a cable
                self.waiting += data
                self._deliver()

    def read(self):
        with self.lock:
            data, self.received = bytes(self.received), bytearray()
            return data

    def switch(self, present):
        with self.lock:
            self.present = present
            self.received.clear()
            self._tell_state()

    # -- side of the host --
    def serve(self, connection):
        """One USB/IP connection from the import to the end."""
        stream = connection.makefile('rb')

        def get(n):
            data = stream.read(n)
            if len(data) != n:
                raise ConnectionError
            return data
        _, operation, _ = struct.unpack('>HHI', get(8))
        record = struct.pack('>256s32sIIIHHHBBBBBB', b'/sys/devices/d11/' + BUSID.encode(), BUSID.encode(), 1, 1, 2,
                             VID, PID, 0x100, 0xef, 2, 1, 1, 1, 2)
        if operation == 0x8005:                                  # list
            connection.sendall(struct.pack('>HHII', 0x111, 5, 0, 1) + record + bytes((2, 2, 1, 0, 10, 0, 0, 0)))
            return
        wanted = get(32).rstrip(b'\0').decode('ascii', 'replace') if operation == 0x8003 else ''
        with self.lock:
            if wanted != BUSID or self.host:
                connection.sendall(struct.pack('>HHI', 0x111, 3, 1))
                return
            self._reset()
            self.host = connection
            connection.sendall(struct.pack('>HHI', 0x111, 3, 0) + record)
        try:
            while True:
                command, number, _, inward, endpoint = struct.unpack('>5I', get(20))
                if command == 1:
                    _, length, _, _, _, request = struct.unpack('>IiiiI8s', get(28))
                    if not 0 <= length <= 1 << 20:
                        raise ConnectionError
                    data = b'' if inward else get(length)
                    with self.lock:
                        self._request(number, inward, endpoint, length, request, data)
                elif command == 2:
                    victim, _ = struct.unpack('>I24s', get(28))
                    with self.lock:
                        self._cancel(number, victim)
                else:
                    raise ConnectionError
        finally:
            with self.lock:
                self.host = None
                self._reset()

    def _answer(self, number, status, data=b'', length=None):
        try:
            self.host.sendall(struct.pack('>5IiiiII8x', 3, number, 0, 0, 0, status,
                                          len(data) if length is None else length, 0, 0, 0) + data)
        except OSError:
            pass                                                 # serve() notices the end

    def _request(self, number, inward, endpoint, length, request, data):
        if endpoint == 0:
            reply = self._control(request, data)
            if reply is None:
                self._answer(number, STALL)
            elif inward:
                self._answer(number, 0, reply)
            else:
                self._answer(number, 0, length=length)
            self._tell_state()
        elif endpoint == 1 and not inward:
            if self.present and len(self.received) < LIMIT:
                self.received += data
            self._answer(number, 0, length=length)
        elif endpoint == 2 and inward:
            self.open = True
            self.reads.append((number, length))
            self._deliver()
        elif endpoint == 3 and inward:
            self.open = True
            self.notices.append(number)
            self._tell_state()
        else:
            self._answer(number, STALL)

    def _control(self, request, data):
        """Endpoint 0: the reply, None if unknown."""
        kind, code, value, _, length = struct.unpack('<BBHHH', request)
        if (kind, code) == (0x80, 6):                            # descriptors
            what, index = value >> 8, value & 0xff
            texts = {0: bytes((4, 3, 9, 4)), 1: text_descriptor(MAKER), 2: text_descriptor(PRODUCT),
                     3: text_descriptor(SERIAL)}
            found = {1: DEVICE, 2: CONFIG, 3: texts.get(index)}.get(what)
            return found and found[:length]
        if (kind, code) == (0, 9):
            self.configured = value
            return b''
        if (kind, code) == (0x21, 0x20):                         # speed and format
            if len(data) != 7:
                return None
            self.line = data
            return b''
        if (kind, code) in ((0, 5), (1, 11), (0x21, 0x22), (0x21, 0x23)) or kind < 3 and code in (1, 3):
            return b''                                           # address, interface, DTR/RTS, break, features
        found = {(0x80, 8): bytes((self.configured & 0xff,)), (0x81, 10): b'\0', (0xa1, 0x21): self.line,
                 (0x80, 0): b'\0\0', (0x81, 0): b'\0\0', (0x82, 0): b'\0\0'}.get((kind, code))
        return found and found[:length]

    def _deliver(self):
        while self.waiting and self.reads:
            number, length = self.reads.popleft()
            data = bytes(self.waiting[:length])
            del self.waiting[:length]
            self.last_read = number, data
            self._answer(number, 0, data)

    def _tell_state(self):
        if self.configured and self.notices and self.told != self.present:
            self.told = self.present
            self.last_notice = self.notices.popleft()
            self._answer(self.last_notice, 0, struct.pack('<BBHHHH', 0xa1, 0x20, 0, 0, 2, 3 if self.present else 0))

    def _cancel(self, number, victim):
        """The host takes a request back."""
        found = victim in self.notices or victim in [n for n, _ in self.reads]
        notice = victim in self.notices or victim == self.last_notice
        if self.last_read and self.last_read[0] == victim:       # crossed with our answer: the host drops the data
            self.waiting[:0] = self.last_read[1]
            self.last_read = None
        if victim in self.notices:
            self.notices.remove(victim)
        self.reads = collections.deque(r for r in self.reads if r[0] != victim)
        if notice and not self.notices:                          # the program closed the port
            self.open, self.told = False, None
            self.waiting.clear()
        try:
            self.host.sendall(struct.pack('>5Ii24x', 4, number, 0, 0, 0, UNLINKED if found else 0))
        except OSError:
            pass


class Server:
    """Offers the adapter on 127.0.0.1."""

    def __init__(self, port=0):
        self.device = Device()
        self.socket = socket.create_server(('127.0.0.1', port))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        with connection:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            try:
                self.device.serve(connection)
            except (OSError, struct.error):
                pass

    def close(self):
        """Pulls the adapter out."""
        self.socket.close()
        with self.device.lock:
            if self.device.host:
                self.device.host.shutdown(socket.SHUT_RDWR)


# -- Windows --
def plug_request(port, old_layout):
    """struct plugin_hardware of usbip-win2 (include/usbip/vhci.h): up to 0.9.8.1 with 3 more fill bytes."""
    data = struct.pack('<Iii32s32s1025s', 0, 0, 0, BUSID.encode(), str(port).encode(), b'127.0.0.1')
    data += bytes(3 * old_layout) + bytes(16) + b'\1'            # no serial number, small delays
    data += bytes(-len(data) % 4)
    return struct.pack('<I', len(data)) + data[4:]


def _controller():
    """Path of the virtual USB socket, None without the driver."""
    import ctypes
    import uuid
    config = ctypes.WinDLL('cfgmgr32')
    guid = ctypes.create_string_buffer(uuid.UUID('b4030c06-dc5f-4fcc-87eb-e5515a0935c0').bytes_le, 16)
    n = ctypes.c_ulong()
    if config.CM_Get_Device_Interface_List_SizeW(ctypes.byref(n), guid, None, 0) or n.value < 2:
        return None
    names = ctypes.create_unicode_buffer(n.value)
    if config.CM_Get_Device_Interface_ListW(guid, None, names, n, 0):
        return None
    return names.value or None


def available():
    """The driver is installed and running."""
    import sys
    if sys.platform != 'win32':
        return False
    try:
        return _controller() is not None
    except (OSError, AttributeError):
        return False


def plug_in(port):
    import ctypes
    from ctypes import wintypes as w
    path = _controller()
    if path is None:
        raise OSError('COM-Port: Treiber fehlt, unter Einrichten installieren / driver missing, see Set up')
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.restype = w.HANDLE
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPDWORD, w.LPVOID]
    k.CloseHandle.argtypes = [w.HANDLE]
    handle = k.CreateFileW(path, 0xc0000000, 3, None, 3, 0x80, None)
    if handle == w.HANDLE(-1).value:
        raise OSError(f'COM-Port: {ctypes.FormatError(ctypes.get_last_error())}')
    try:
        for old_layout in (True, False):
            request = plug_request(port, old_layout)
            data, done = ctypes.create_string_buffer(request, len(request)), w.DWORD()
            if k.DeviceIoControl(handle, 0x22e018, data, len(request), data, 8, ctypes.byref(done), None):
                return
            error = ctypes.get_last_error()
        raise OSError(f'COM-Port: {ctypes.FormatError(error)} ({error})')
    finally:
        k.CloseHandle(handle)


def com_name():
    """The COM number Windows gave the adapter, None while it is not ready."""
    import ctypes
    import winreg
    config = ctypes.WinDLL('cfgmgr32')
    node, text = ctypes.c_ulong(), ctypes.create_unicode_buffer(256)
    if config.CM_Locate_DevNodeW(ctypes.byref(node), f'USB\\VID_{VID:04X}&PID_{PID:04X}\\{SERIAL}', 0):
        return None
    if config.CM_Get_Child(ctypes.byref(node), node, 0) or config.CM_Get_Device_IDW(node, text, 256, 0):
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            f'SYSTEM\\CurrentControlSet\\Enum\\{text.value}\\Device Parameters') as key:
            return winreg.QueryValueEx(key, 'PortName')[0]
    except OSError:
        return None


class Line:
    """The adapter as line of serial_port.SerialPort. It stays plugged in while the control is off."""
    server = None

    def __init__(self):
        if Line.server is None:
            server = Server()
            try:
                plug_in(server.port)
            except OSError:
                server.close()
                raise
            Line.server = server
        self.device = Line.server.device
        self.device.switch(True)
        self.com, self.asked = None, 0

    @property
    def name(self):
        if self.com is None and time.monotonic() > self.asked + 1:
            self.asked = time.monotonic()
            self.com = com_name()
        return self.com or 'COM …'

    def exchange(self, out):
        if out:
            self.device.write(bytes(out))
            out.clear()
        return self.device.read()

    def close(self):
        self.device.switch(False)


def unplug():
    if Line.server:
        Line.server.close()
        Line.server = None
