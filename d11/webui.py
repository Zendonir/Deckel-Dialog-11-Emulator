"""Browser interface: screen, operator panel, PLC inputs and 3D view.

HTTP interface (GET: /screen.png, /status, /machine, /keys):
    POST /key?name=Softkey 1 | code=312   [&shift=1]     press a key
    POST /type?text=G0 X10                               type characters
    POST /hold?name=X%2B&down=1|0                        hold / release a key
    POST /drives?on=1|0    POST /keyswitch?pos=RUN|KD|2|4
    POST /switch?col=4&pos=16                            rotary switch
    POST /input?word=26&bit=2&value=1                    PLC input
    POST /axis?k=0&mm=1                                  move an axis by hand
    POST /power?on=1|0   [&import=1]                     on / off (off saves the CMOS); import: read the .TAP again
Set-up, only while the control is off (GET /setup shows the state):
    POST /upload?name=x.bin   [&board=NPM&chip=IC1]      body = EPROM dump, .TAP or ZIP; answers what it was
    POST /settings?version=7.07&npm=&mods=a.zip|b.zip&serial=com&baud=9600       any of them
    POST /driver                                         Windows: driver for the own COM port, then serial=com
    POST /remove?tape=1 | mod=a.zip
"""
import json
import signal
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import firmware, keymap, lab, machine, screen, setup, state
from .npc import RAM_OUT
from .serial_port import SerialPort
from .system import SECOND

WEB = Path(__file__).with_name('web')
TYPES = {'.js': 'text/javascript; charset=utf-8', '.txt': 'text/plain; charset=utf-8'}
INPUT_WORDS = range(24, 30)
SHIFT = keymap.FUNCTIONS['Shift']


class Emulator:
    """The control in its own thread. lock guards every access to the System."""

    def __init__(self, options=None, fast=False):
        self.options, self.fast = options or {}, fast            # options override the saved settings
        self.lock = threading.RLock()
        self.firmware = self.tape = self.problem = None
        self.s = self.r = self.serial = None
        self.mode = 'off'                        # off, import, on, stopped (error)
        self.message, self.progress = '', 0.0
        self.key_switch, self.drives, self.shift = 'RUN', False, False
        self.keys = keymap.KeyQueue()
        self.switches = {c: v['default'] for c, v in keymap.SWITCHES.items()}
        self.speed = 0.0
        self.thread = None
        self._png = (None, b'')
        setup.prepare()
        self.reload()

    def reload(self):
        """Reads settings and firmware again; problem says why the control cannot be switched on."""
        self.config = {**setup.settings(), **self.options}
        c = self.config
        self.firmware = self.tape = self.problem = None
        try:
            self.firmware = firmware.load(c['version'], c['npm'], [setup.MODS / m for m in c['mods']])
            self.tape = setup.tape()
        except (OSError, ValueError) as e:
            self.firmware, self.problem = None, str(e)

    def power(self, on, read_tape=False):
        if on and self.mode == 'off':
            if self.firmware is None:
                raise ValueError(self.problem)
            if self.thread:
                self.thread.join()
            self.mode, self.message = 'on', ''
            self.thread = threading.Thread(target=self._work, args=(read_tape,), daemon=True)
            self.thread.start()
        elif not on and self.mode in ('on', 'stopped'):
            self.mode = 'off'
            self.thread.join()
            with self.lock:
                self._forget()                   # after an error

    def _work(self, read_tape):
        try:
            self._start(read_tape)
        except Exception as e:                   # parameter file or serial port
            self.message = str(e)
            with self.lock:
                self._forget()
            self.mode = 'off'
            return
        try:
            self._loop(self.s, self.r)
            with self.lock:
                self._save()
        except Exception as e:
            self.message = str(e)
            self.mode = 'stopped'                # keeps the screen

    def _start(self, read_tape):
        cmos = state.load(self.firmware)
        if self.tape and (cmos is None or read_tape):
            self.mode = 'import'
            cmos = machine.import_tape(self.firmware, self.tape.read_bytes(), self._note)
            state.save(self.firmware, cmos)
            self.mode = 'on'
        with self.lock:
            self.s = machine.build(self.firmware, cmos)
            self.r = machine.Run(self.s, self.key_switch)
            for column, pos in self.switches.items():
                self._turn(column, pos)
            if self.config['serial'] != '':
                self.serial = SerialPort(self.s, self.config['serial'], self.config['baud'])
                self.r.on_slices = self.serial.service
        self.message = ''

    def _save(self):
        self.keys.clear(self.s.nbp)
        if self.s.power_down():
            self.message = f'ausgeschaltet, gespeichert in {state.save(self.firmware, self.s.cmos).name}'
        else:
            self.message = 'ausgeschaltet, nicht gespeichert (Steuerung war noch nicht bereit)'
        self._forget()

    def _forget(self):
        if self.serial:
            self.serial.close()
        if self.s:
            self.s.close()
        self.s = self.r = self.serial = None
        self.drives = self.shift = False
        self.keys = keymap.KeyQueue()

    # -- set-up --
    def configure(self, action):
        """Runs action() while the control is off, then reads everything again."""
        with self.lock:
            if self.mode != 'off':
                raise ValueError('zuerst ausschalten / switch off first')
            result = action()
            self.reload()
            return result

    def use_com_port(self):
        self.configure(lambda: None)             # only while off; the driver setup itself must not block the page
        setup.com_driver.install()
        self.configure(lambda: setup.change(serial='com'))

    def _loop(self, s, r):
        start, first = time.monotonic(), s.slice
        mark, count = start, first
        while self.mode == 'on':
            with self.lock:
                r.key_switch = self.key_switch
                left = 200
                while left:
                    n = self.keys.advance(s.nbp, left)
                    r.run(n)
                    left -= n
            now = time.monotonic()
            if now - mark > 2:
                self.speed = (s.slice - count) / (now - mark) / SECOND
                mark, count = now, s.slice
            ahead = (s.slice - first) / SECOND - (now - start)
            if ahead < -0.5:                     # slower than the machine: do not catch up later
                start, first = now, s.slice
            elif ahead > 0 and not self.fast:
                time.sleep(ahead)
            else:
                time.sleep(0)                    # let the web server have the lock

    def _note(self, message, progress):
        self.message, self.progress = message, progress

    # -- operating; the System must be on --
    def on(self):
        if self.s is None:
            raise ValueError('Steuerung ist aus')
        return self.s

    def press(self, key, shift=False):
        pos = keymap.find(key)
        with self.lock:
            self.on()
            if pos == SHIFT:                     # Shift acts on the next key
                self.shift = not self.shift
                return
            self.keys.add(pos, shift or self.shift)
            self.shift = False

    def type_text(self, text):
        keys = [keymap.find(ch) for ch in text]
        with self.lock:
            self.on()
            for k in keys:
                self.keys.add(k)

    def hold(self, key, down):
        with self.lock:
            nbp = self.on().nbp
            (nbp.press if down else nbp.release)(*keymap.find(key))

    def set_drives(self, on):
        with self.lock:
            machine.set_drives(self.on(), on)
            self.drives = on

    def set_key_switch(self, pos):
        if pos not in machine.KEY_SWITCH:
            raise ValueError('Schlüsselschalter: ' + ', '.join(machine.KEY_SWITCH))
        self.key_switch = pos

    def _turn(self, column, pos):
        self.s.nbp.release(*keymap.switch_position(column, self.switches[column]))
        self.s.nbp.release(*keymap.switch_position(column, keymap.SWITCHES[column]['default']))
        self.s.nbp.press(*keymap.switch_position(column, pos))

    def set_switch(self, column, pos):
        keymap.switch_position(column, pos)
        with self.lock:
            if self.s:
                self._turn(column, pos)
            self.switches[column] = pos

    def set_input(self, word, bit, on):
        if not (1 <= word < 0x80 and 0 <= bit < 16):
            raise ValueError('kein solcher Eingang')
        with self.lock:
            machine.set_bit(self.on().npc, word, bit, on)

    def move_axis(self, k, mm):
        if not (0 <= k < 4 and -50 <= mm <= 50):
            raise ValueError('Achse 0-3, höchstens 50 mm')
        with self.lock:
            self.on().nrp.axes.move(k, mm * machine.COUNTS_PER_MM)

    # -- looking --
    def png(self):
        with self.lock:
            now = self.s and self.s.slice
            if self._png[0] == now and self._png[1]:
                return self._png[1]
            pixels = screen.compose(self.s) if self.s else bytes(screen.WIDTH * screen.HEIGHT)
        self._png = now, screen.png(pixels)
        return self._png[1]

    def status(self):
        with self.lock:
            s = self.s
            st = dict(mode=self.mode, message=self.message, progress=round(self.progress, 3),
                      version=self.firmware and self.firmware.version, mod=self.firmware and self.firmware.mod,
                      ready=self.firmware is not None, mods=self.config['mods'], key_switch=self.key_switch,
                      drives=self.drives, shift=self.shift, keys_waiting=len(self.keys.waiting),
                      switches=self.switches, speed=round(self.speed, 2),
                      tape=self.tape.name if self.tape else None, serial=self.serial and self.serial.name)
            if s:
                st.update(slice=s.slice, seconds=round(s.slice / SECOND, 2), run_state=lab.run_state(s),
                          errors=self.r.errors[-5:], pc={b.name: f'{b.pc:x}' for b in s.boards + [s.npc, s.nbp]},
                          inputs={n: f'{s.npc.get_input(n):04x}' for n in INPUT_WORDS})
        return st

    def machine_state(self):
        with self.lock:
            s = self.s
            if s is None:
                return dict(axes=None, nc=None, spindle=False, direction=0, coolant=False)
            return dict(axes=lab.position(s), nc=lab.nc_position(s), spindle=bool(s.npc.word(RAM_OUT, 24) & 0x100),
                        direction=s.spindle.direction() if s.spindle else 0,
                        coolant=bool(s.npc.word(RAM_OUT, 26) & 0x40))


def page(emu):
    data = dict(names={n: keymap.code(*p) for n, p in keymap.KEYS.items()}, machineKeys=list(keymap.MACHINE_KEYS),
                switches=keymap.SWITCHES, keySwitch=list(machine.KEY_SWITCH), inputWords=list(INPUT_WORDS))
    return (WEB / 'page.html').read_text(encoding='utf-8').replace('/*DATA*/null', json.dumps(data))


def new_settings(q):
    out = {k: q[k] for k in ('serial', 'baud') if k in q}
    out.update({k: q[k] or None for k in ('version', 'npm') if k in q})
    if 'mods' in q:
        out['mods'] = [m for m in q['mods'].split('|') if m]
    return out


def handler(emu):
    def key(q):
        return int(q['code']) if 'code' in q else q['name']

    actions = {
        '/key': lambda q: emu.press(key(q), q.get('shift') == '1'),
        '/type': lambda q: emu.type_text(q['text']),
        '/hold': lambda q: emu.hold(key(q), q['down'] == '1'),
        '/drives': lambda q: emu.set_drives(q['on'] == '1'),
        '/keyswitch': lambda q: emu.set_key_switch(q['pos']),
        '/switch': lambda q: emu.set_switch(int(q['col']), int(q['pos'])),
        '/input': lambda q: emu.set_input(int(q['word']), int(q['bit']), q['value'] == '1'),
        '/axis': lambda q: emu.move_axis(int(q['k']), float(q['mm'])),
        '/settings': lambda q: emu.configure(lambda: setup.change(**new_settings(q))),
        '/remove': lambda q: emu.configure(lambda: setup.remove_mod(q['mod']) if 'mod' in q else setup.remove_tape()),
        '/driver': lambda q: emu.use_com_port(),
        '/power': lambda q: emu.power(q['on'] == '1', q.get('import') == '1'),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body=b'', kind='text/plain; charset=utf-8'):
            body = body.encode() if isinstance(body, str) else body
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def foreign(self):
            """Requests from other web pages must not operate the emulator."""
            host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
            origin = self.headers.get('Origin')
            local = host in ('127.0.0.1', 'localhost', '[::1]') or self.server.server_address[0] not in ('127.0.0.1', '::1')
            return not local or origin and urlparse(origin).netloc != self.headers.get('Host')

        def do_GET(self):
            path = urlparse(self.path).path
            if self.foreign():
                return self.send(403)
            if path == '/':
                self.send(200, page(emu), 'text/html; charset=utf-8')
            elif path == '/screen.png':
                self.send(200, emu.png(), 'image/png')
            elif path == '/status':
                self.send(200, json.dumps(emu.status()), 'application/json')
            elif path == '/machine':
                self.send(200, json.dumps(emu.machine_state()), 'application/json')
            elif path == '/setup':
                self.send(200, json.dumps({**setup.overview(), 'problem': emu.problem, 'fixed': emu.options}, default=str),
                          'application/json')
            elif path == '/keys':
                self.send(200, json.dumps(list(keymap.KEYS)), 'application/json')
            elif path.startswith('/static/') and '/' not in path[8:]:
                f = WEB / 'static' / path[8:]
                if f.suffix in TYPES and f.is_file():
                    return self.send(200, f.read_bytes(), TYPES[f.suffix])
                self.send(404)
            else:
                self.send(404)

        def do_POST(self):
            u = urlparse(self.path)
            if self.foreign():
                return self.send(403)
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            try:
                if u.path == '/upload':
                    n = int(self.headers.get('Content-Length') or 0)
                    if n > setup.LIMIT:
                        self.close_connection = True
                        return self.send(413, 'zu groß / too large')
                    data = self.rfile.read(n)
                    place = (q['board'], q['chip']) if 'chip' in q else None
                    lines = emu.configure(lambda: setup.add(q['name'], data, place))
                    return self.send(200, json.dumps(lines), 'application/json')
                if u.path not in actions:
                    return self.send(404)
                actions[u.path](q)
            except OSError as e:
                return self.send(400, str(e))
            except (KeyError, ValueError) as e:
                return self.send(400, str(e.args[0]) if e.args else 'error')
            self.send(204)
    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != 'win32'                    # there two programs could share the port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):       # the browser left early
            super().handle_error(request, client_address)


def running(port):
    """Is an emulator already answering on this port?"""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/status', timeout=2) as r:
            return 'key_switch' in json.load(r)
    except (OSError, ValueError):
        return False


def save_when_the_window_closes(emu):
    """Windows ends the program as soon as this handler returns."""
    import ctypes
    kernel = ctypes.WinDLL('kernel32')

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def closing(event):
        if event in (2, 5, 6):                   # window closed, logoff, shutdown
            emu.power(False)
            return 1
        return 0
    kernel.SetConsoleCtrlHandler(closing, 1)
    kernel.SetConsoleTitleW('Dialog 11 Emulator')
    return closing                               # must stay alive


def serve(emu, host='127.0.0.1', port=8011, opened=None):
    """Runs until Ctrl+C, then switches the control off and saves."""
    server = Server((host, port), handler(emu))
    for name in ('SIGTERM', 'SIGINT'):
        signal.signal(getattr(signal, name), signal.default_int_handler)
    keep = save_when_the_window_closes(emu) if sys.platform == 'win32' else None       # noqa: F841
    if emu.firmware:
        emu.power(True)
    if opened:
        opened(f'http://{"127.0.0.1" if host in ("", "0.0.0.0") else host}:{server.server_address[1]}/')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        emu.power(False)
        print(emu.message, flush=True)
