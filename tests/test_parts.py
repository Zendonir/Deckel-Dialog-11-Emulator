"""Tests that need no firmware."""
import ctypes
import io
import os
import socket
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from d11 import firmware as F
from d11 import keymap, mod_check, mod_package, screen, serial_port, setup, state, usb_com
from d11.boards import NGE
from d11.chips.hd63484 import HD63484
from d11.chips.mc6840 import MC6840
from d11.chips.mc68681 import MC68681, baud_rate
from d11.chips.mc68901 import MC68901
from d11.chips.z8036 import Z8036, Z8036Bus
from d11.cpu68k import CPU_68000, CPU_68020, Board, Registers
from d11.nbp import NBP


class UsbHost:
    """The host side of USB/IP, as the Windows driver does it."""

    def __init__(self, port):
        self.socket = socket.create_connection(('127.0.0.1', port), 5)
        self.stream, self.number = self.socket.makefile('rb'), 0
        self.socket.sendall(struct.pack('>HHI32s', 0x111, 0x8003, 0, usb_com.BUSID.encode()))
        self.device = self.stream.read(320)

    def submit(self, endpoint, inward, length=0, data=b'', request=bytes(8)):
        self.number += 1
        self.socket.sendall(struct.pack('>5IIiiiI8s', 1, self.number, 0x10001, inward, endpoint, 0,
                                        length or len(data), 0, 0, 0, request) + data)
        return self.number

    def answer(self, inward=True):
        head = struct.unpack('>5Iii', self.stream.read(28))
        self.stream.read(20)
        return head[0], head[1], head[5], self.stream.read(head[6]) if inward and head[0] == 3 else b''

    def control(self, kind, code, value=0, length=0, data=b''):
        self.submit(0, kind >> 7, length, data, struct.pack('<BBHHH', kind, code, value, 0, length or len(data)))
        return self.answer(kind >> 7)[2:]

    def unlink(self, victim):
        self.number += 1
        self.socket.sendall(struct.pack('>6I24x', 2, self.number, 0x10001, 0, 0, victim))
        return self.answer()[2]


class ComPort(unittest.TestCase):
    def test_usb_serial_adapter(self):
        server = usb_com.Server()
        self.addCleanup(server.close)
        device = server.device
        device.switch(True)
        h = UsbHost(server.port)
        self.addCleanup(h.socket.close)
        self.assertEqual(h.device[2:8], bytes((0, 3, 0, 0, 0, 0)))
        self.assertEqual(h.control(0x80, 6, 0x100, 64), (0, usb_com.DEVICE))
        self.assertEqual(h.control(0x80, 6, 0x200, 9), (0, usb_com.CONFIG[:9]))
        self.assertEqual(h.control(0x80, 6, 0x200, 255), (0, usb_com.CONFIG))
        self.assertEqual(h.control(0x80, 6, 0x303, 255)[1][2:].decode('utf-16-le'), usb_com.SERIAL)
        self.assertEqual(h.control(0x80, 6, 0x600, 10)[0], usb_com.STALL)
        self.assertEqual(h.control(0, 9, 1), (0, b''))
        line = struct.pack('<IBBB', 19200, 0, 0, 8)
        self.assertEqual(h.control(0x21, 0x20, data=line), (0, b''))
        self.assertEqual(h.control(0xa1, 0x21, length=7), (0, line))
        device.write(b'lost')                                               # no program has the port open
        notice = h.submit(3, 1, 16)
        self.assertEqual(h.answer(), (3, notice, 0, bytes((0xa1, 0x20, 0, 0, 0, 0, 2, 0, 3, 0))))
        notice, read = h.submit(3, 1, 16), h.submit(2, 1, 64)
        self.assertEqual(h.unlink(read), usb_com.UNLINKED)
        first = h.submit(2, 1, 4)
        device_data = b'ABCDEF'
        while not device.reads:
            pass
        device.write(device_data)
        self.assertEqual(h.answer(), (3, first, 0, b'ABCD'))
        self.assertEqual(h.unlink(first), 0)                                # crossed: the data comes again
        again = h.submit(2, 1, 64)
        self.assertEqual(h.answer(), (3, again, 0, b'ABCDEF'))
        out = h.submit(1, 0, data=b'hello')
        self.assertEqual(h.answer(False)[:3], (3, out, 0))
        self.assertEqual(device.read(), b'hello')
        h.unlink(notice)                                                    # the program closes the port
        self.assertFalse(device.open)

    def test_request_to_the_windows_driver(self):
        old, new = usb_com.plug_request(1234, True), usb_com.plug_request(1234, False)
        self.assertEqual((len(old), len(new)), (1124, 1120))
        for r in (old, new):
            self.assertEqual(struct.unpack('<I', r[:4])[0], len(r))
            self.assertEqual((r.index(b'1-1'), r.index(b'1234'), r.index(b'127.0.0.1')), (12, 44, 76))
        self.assertEqual((old[1120], new[1117]), (1, 1))


class Processors(unittest.TestCase):
    def board(self, cpu, program, start=0x400):
        b = Board('test', cpu)
        self.addCleanup(b.close)
        rom = bytearray(0x1000)
        rom[0:8] = (0x3000).to_bytes(4, 'big') + start.to_bytes(4, 'big')
        rom[44:48] = (0x2000).to_bytes(4, 'big')                            # line F exception
        rom[start:start + len(program)] = program
        b.map(0, 0x1000, rom, writable=False)
        b.map(0x2000, 0x1000)
        b.reset()
        return b

    def test_68000_program_device_and_breakpoint(self):
        # moveq #5,d0 / add.w $8000,d0 / move.w d0,$2000 / bra self
        b = self.board(CPU_68000, bytes.fromhex('7005 d078 7000 31c0 2000 60fe'.replace(' ', '')))
        b.attach(0x7000, 0x7001, Registers(2))
        b.write(0x7000, 2, 37)
        b.breakpoints([0x40a])
        self.assertEqual(b.run(1000), 'breakpoint')
        self.assertEqual(b.peek(0x2000, 2), 42)
        self.assertEqual(b.pc, 0x40a)

    def test_coprocessor_opcode_ends_in_the_line_f_exception(self):
        for cpu in (CPU_68000, CPU_68020):
            for op in ('f2000000', 'f0000000'):
                b = self.board(cpu, bytes.fromhex(op))
                b.write(0x2000, 2, 0x60fe)
                b.run(1000)
                self.assertEqual(b.pc, 0x2000, op)

    def test_read_fault_is_a_bus_error(self):
        b = self.board(CPU_68000, bytes.fromhex('30390000900060fe'))        # move.w $9000,d0
        b.set_read_faults([0x9000])
        b.run(100)
        self.assertNotEqual(b.pc, 0x406)

    def test_nge_timer_interrupt_lasts_until_it_is_taken_back(self):
        # main: move #$2000,sr / bra self; timer: addq.w #1,$2000 / move.b #8,$40011b / rte
        rom = bytearray(0x1000)
        rom[0:8] = (0x3000).to_bytes(4, 'big') + (0xa0010).to_bytes(4, 'big')
        rom[0x10:0x16] = bytes.fromhex('46fc200060fe')
        rom[0x20:0x2e] = bytes.fromhex('5278200013fc00080040011b4e73')
        b = NGE(bytes(0xa0000) + bytes(rom), (ctypes.c_uint8 * 0x20000)(), (ctypes.c_uint8 * 0x10000)())
        self.addCleanup(b.close)
        b.write(0x86 * 4, 4, 0xa0020)
        b.reset()
        b.run(500)
        for n in 1, 2:
            b.set_irq(2)
            b.run(5000)
            self.assertEqual(b.peek(0x2000, 2), n)

    def test_board_slots_are_reused(self):
        for _ in range(20):
            self.board(CPU_68000, b'\x60\xfe').close()

    def test_6809(self):
        rom = bytearray(0x4000)
        rom[0:7] = bytes.fromhex('862ab7012320fe')                         # lda #42 / sta $0123 / bra self
        rom[0x3ffe:] = b'\xc0\x00'
        p = NBP(rom)
        self.addCleanup(p.close)
        p.reset()
        p.run(100)
        self.assertEqual(p.ram[0x123], 42)


class Chips(unittest.TestCase):
    def test_duart(self):
        d = MC68681()
        sent = []
        d.a.sink = sent.append
        d.write(5, 1, 0x05)                                                 # both directions on
        d.write(1, 1, 0x13), d.write(1, 1, 0x07)
        d.write(7, 1, 0x55)
        d.tick(0.01)
        d.a.receive(0x41)
        self.assertEqual((sent, d.read(7, 1)), ([0x55], 0x41))
        self.assertEqual((baud_rate(11, 0), baud_rate(12, 0x80)), (9600, 19200))

    def test_timers_count(self):
        m = MC68901()
        m.write(0x10, 10), m.write(0x0d, 1)
        m.tick(400)
        t = MC6840()
        t.tick(10)
        c = Z8036()
        b = Z8036Bus(c)
        b.write(1, 0)                                                       # leave the reset state
        c.tick_counts(5)
        self.assertFalse(c.irq)

    def graphics(self):                                                     # start 4 words early, as the firmware does
        g = HD63484()
        g.reg.update({2: 0x200, 4: 0x4000, 6: 0x4000, 0x8a: 400, 0xca: 160, 0xcc: 15, 0xce: 0xfffc})
        return g

    def command(self, g, *words):
        g.write(0, 0)
        for w in words:
            g.write(1, w & 0xffff)

    def test_drawing_reaches_the_screen(self):
        g = self.graphics()
        a = 160 * 399
        self.command(g, 0x0400, 0x4000 | a >> 12, (a & 0xfff) << 4)         # origin = lower left corner
        self.command(g, 0x0801, 0x2222), self.command(g, 0x0807, 0x00f0)
        self.command(g, 0x1800, 1, 0xffff), self.command(g, 0x8000, 10, 10)
        self.command(g, 0xc400, 4, 2)                                       # filled rectangle 5 x 3
        self.command(g, 0x8000, 100, 100), self.command(g, 0xa800, 20)      # circle
        s = type('S', (), {'nge': type('N', (), {'graphics': g})})
        p = screen.compose(s)
        rows = [bytes(p[y * 640 + 9:y * 640 + 16]) for y in range(386, 391)]
        self.assertEqual(rows, [b'\0' * 7] + [b'\0\2\2\2\2\2\0'] * 3 + [b'\0' * 7])
        self.assertEqual(p[299 * 640 + 120], 2)
        self.assertEqual(p[299 * 640 + 100], 0)
        self.assertTrue(screen.png(p).startswith(b'\x89PNG'))


class Files(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def fill(self, version):
        for i, (b, c) in enumerate(F.required(version)):
            size = F.BOARDS[b][1]
            data = bytes([i + 1]) * size
            p = self.dir / b / F.slots(b)[c] / 'dump.rom'
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

    def test_unknown_dumps_by_folder(self):
        with self.assertRaises(FileNotFoundError) as e:
            F.load(root=self.dir)
        self.assertIn('NPP: A, B', str(e.exception))
        self.fill('7.07')
        fw = F.load(root=self.dir)
        self.assertEqual((fw.version, fw.npm_set, len(fw.chips)), ('7.07', F.OWN, 35))
        self.assertEqual(len(fw.notes), 35)
        self.assertEqual(fw.lanes('NSI', 'B', 'A')[:2], bytes([fw['NSI', 'B'][0], fw['NSI', 'A'][0]]))
        with self.assertRaises(FileNotFoundError):
            F.load('4.274B', root=self.dir)

    def test_wrong_size_is_not_used(self):
        p = self.dir / 'NBP' / 'IC10' / 'x.rom'
        p.parent.mkdir(parents=True)
        p.write_bytes(b'\1\2\3')
        found, notes = F.scan(self.dir)
        self.assertEqual((found, len(notes)), ({}, 1))
        self.assertEqual(F.normalize(b'ab' * 4, 2), b'ab')

    def test_other_files_are_skipped_silently(self):
        p = self.dir / 'NPP-04' / 'GAL16V8A.JED'
        p.parent.mkdir(parents=True)
        p.write_bytes(b'JEDEC')
        self.assertEqual(F.scan(self.dir), ({}, []))

    def test_mod_package(self):
        self.fill('7.07')
        old = F.load(root=self.dir)
        original, new = old['NSI', 'A'], bytes(reversed(range(256))) * 256
        pack = self.dir / 'mod.zip'
        with zipfile.ZipFile(pack, 'w') as z:
            z.writestr('NSI_A.bin', new)
            z.writestr('README.txt', f'SHA-256 new: {F.sha256(new)}\nSHA-256 original: {F.sha256(original)}\n')
        fw = F.load(mods=[pack], root=self.dir)
        self.assertEqual(fw['NSI', 'A'], new)
        self.assertEqual(fw['NSI', 'B'], old['NSI', 'B'])
        self.assertTrue(fw.mod and fw.mod != old.mod)
        with self.assertRaises(ValueError):
            fw.replaced(mod_package.read_package(pack))                     # original no longer there

    def test_state_keeps_backups(self):
        state.DATA, before = self.dir / 'data', state.DATA
        self.addCleanup(setattr, state, 'DATA', before)
        fw = F.Firmware('7.07', 'x', {})
        self.assertIsNone(state.load(fw))
        for i in range(6):
            state.save(fw, bytes([i]) * 0x10000)
        self.assertEqual(state.load(fw)[0], 5)
        self.assertEqual(sorted(p.name for p in state.DATA.iterdir()),
                         ['V7.07.cmos', 'V7.07.cmos.1', 'V7.07.cmos.2', 'V7.07.cmos.3'])
        fw.mod = 'abc'
        self.assertEqual(state.load(fw)[0], 5)                              # a new mod starts from the original

    def test_setup_sorts_files(self):
        for name, value in (('ROOT', self.dir), ('FIRMWARE', self.dir / 'firmware')):
            self.addCleanup(setattr, F, name, getattr(F, name))
            setattr(F, name, value)
        for name, value in (('SETTINGS', self.dir / 'data/settings.json'), ('DATA', self.dir / 'data'),
                            ('MACHINE', self.dir / 'machine'), ('MODS', self.dir / 'mods')):
            self.addCleanup(setattr, setup, name, getattr(setup, name))
            setattr(setup, name, value)
        scan, F.scan = F.scan, lambda: scan(F.FIRMWARE)
        self.addCleanup(setattr, F, 'scan', scan)
        setup.prepare()
        rom = bytes(range(128)) * 256
        known = {F.sha256(rom): ['7.07', 'NPC', 'D12', None]}
        ids, F.IDS = F.IDS, known
        self.addCleanup(setattr, F, 'IDS', ids)
        result = lambda *a: [x['result'] for x in setup.add(*a)]
        pack = io.BytesIO()
        with zipfile.ZipFile(pack, 'w') as z:
            z.writestr('a/x.bin', rom), z.writestr('a/liesmich.txt', 'text'), z.writestr('a/y.bin', b'?' * 9)
        self.assertEqual(result('alles.zip', pack.getvalue()), ['firmware', 'skipped'])
        self.assertEqual(result('doppelt.bin', rom * 2), ['known'])            # read as a larger type
        self.assertEqual(result('nochmal.bin', rom), ['known'])
        self.assertTrue((F.FIRMWARE / 'NPC/D12_IC12/7.07.bin').is_file())
        own = b'\1\2' * 0x4000
        self.assertEqual(result('own.bin', own), ['unknown'])
        self.assertEqual(result('own.bin', own[:-2], ('NPM', 'IC1')), ['error'])
        self.assertEqual(result('own.bin', own, ('NPM', 'IC1')), ['firmware'])
        self.assertEqual(result('own2.bin', own[::-1], ('NPM', 'IC1')), ['firmware'])
        self.assertEqual(len(F.scan()[0]), 2)
        self.assertEqual(result('..\\..\\a.tap', b'x') + result('/b.TAP', b'y'), ['tape', 'tape'])
        self.assertEqual(setup.tape().name, 'b.TAP')
        self.assertEqual(sorted(p.name for p in setup.MACHINE.iterdir()), ['a.tap.alt', 'b.TAP'])
        mod = io.BytesIO()
        with zipfile.ZipFile(mod, 'w') as z:
            z.writestr('n.bin', b'new'), z.writestr('README.txt', f'SHA-256 new: {F.sha256(b"new")}\nSHA-256 original: {F.sha256(rom)}\n')
        self.assertEqual(result('mod.zip', mod.getvalue()), ['mod'])
        self.assertEqual(setup.settings()['mods'], ['mod.zip'])
        setup.change(serial=' COM10 ', baud='19200')
        setup.remove_mod('mod.zip')
        s = setup.overview()
        self.assertEqual((s['settings']['mods'], s['settings']['serial'], s['settings']['baud'], s['tape']),
                         ([], 'COM10', 19200, 'b.TAP'))
        with self.assertRaises(ValueError):
            setup.change(baud=1)

    def test_folders_in_the_repository_are_complete(self):
        for b in F.BOARDS:
            for name in F.slots(b).values():
                self.assertTrue((F.FIRMWARE / b / name / 'LIESMICH.txt').is_file(), f'{b}/{name}')


class Serial(unittest.TestCase):
    """The control is replaced by a loop: every received character is sent back."""

    def port(self, name):
        duart = MC68681()
        duart.write(5, 1, 0x05)
        duart.write(1, 1, 0x13), duart.write(1, 1, 0x07)
        system = type('S', (), {'nsi': type('N', (), {'duart1': duart}), 'slice': 0})()
        port = serial_port.SerialPort(system, name, 9600)
        self.addCleanup(port.close)
        return port, system, duart

    def echo(self, port, system, duart, read, count):
        got = b''
        for _ in range(20000):
            system.slice += port.service(system)
            if duart.a.rx:
                duart.write(7, 1, duart.read(7, 1))
            duart.tick(0.0025)
            try:
                got += read(100)
            except BlockingIOError:
                pass
            if len(got) >= count:
                break
        return got

    def test_tcp(self):
        port, system, duart = self.port('0')
        data = bytes(range(256))
        with socket.create_connection(port.line.server.getsockname()) as c:
            c.setblocking(False)
            c.send(data)
            self.assertEqual(self.echo(port, system, duart, c.recv, 256), data)
        self.assertGreater(system.slice, 255 * 4.1)                         # not faster than 9600 baud

    @unittest.skipUnless(hasattr(os, 'openpty'), 'Linux and macOS')
    def test_virtual_serial_port(self):
        with tempfile.TemporaryDirectory() as d:
            state.DATA, before = Path(d), state.DATA
            self.addCleanup(setattr, state, 'DATA', before)
            port, system, duart = self.port('pty')
            data = bytes(range(256))
            fd = os.open(Path(d) / 'serial', os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            os.write(fd, data)
            self.assertEqual(self.echo(port, system, duart, lambda n: os.read(fd, n), 256), data)
            os.close(fd)

    def test_wrong_name(self):
        with self.assertRaises(ValueError):
            serial_port.open_line('LPT1', 9600)


class Keys(unittest.TestCase):
    def test_names_and_codes(self):
        for name, pos in keymap.KEYS.items():
            self.assertEqual(keymap.find(keymap.code(*pos)), pos, name)
        self.assertEqual(keymap.find('x'), keymap.find('X'))
        with self.assertRaises(KeyError):
            keymap.find('no such key')

    def test_queue_holds_shift_with_the_key(self):
        held, log = set(), []
        panel = type('P', (), {'press': lambda _, *k: held.add(k), 'release': lambda _, *k: held.discard(k)})()
        q = keymap.KeyQueue()
        q.add((1, 0, 2), shift=True)
        q.add((8, 1, 1))
        while q.busy:
            n = q.advance(panel, 200)
            log.append((frozenset(held), n))
        q.advance(panel, 200)
        shift = keymap.FUNCTIONS['Shift']
        time = lambda keys: sum(n for h, n in log if h == keys)
        self.assertEqual([time({shift}), time({shift, (1, 0, 2)}), time({(8, 1, 1)}), held],
                         [q.LEAD, q.HOLD, q.HOLD, set()])

    def test_differences(self):
        self.assertEqual(mod_check.differences(b'abcdef' + b'x' * 40 + b'a', b'aXcdeY' + b'x' * 40 + b'b'),
                         [(1, 5), (46, 46)])


if __name__ == '__main__':
    unittest.main()
