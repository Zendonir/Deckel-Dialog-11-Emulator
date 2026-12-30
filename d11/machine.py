"""The machine around the control: key switch, drives, axes, spindle, gearbox.

boot() returns the running control, import_tape() reads the machine parameters
(.TAP file of the own control) the way the operator does.

Everything that depends on the machine can be changed in machine/config.json
(see machine/LIESMICH.md). The defaults suit the PLC program 4B092 (FP 2/3/4 A
type with three axes and shift gearbox).
"""
import json

from . import keymap
from .firmware import ROOT
from .npc import RAM_M, RAM_OUT
from .system import SECOND, System

CONFIG = ROOT / 'machine' / 'config.json'
KEY_SWITCH = {'RUN': 8, 'KD': 1, '2': 2, '4': 4}   # input word 0, bits 11-8
COUNTS_PER_MM = 1000
READY_AT = {'7.07': 160000, '4.274B': 230000}      # slice from which the drives may be switched on
ERROR_CODE = 0x18210                               # global RAM: internal error code of the NRP

DEFAULTS = {
    # input words of the PLC with the drives off
    'inputs': {'24': '4005', '25': '4830', '26': '2A00', '30': 'FFFF', '31': 'FFFF', '48': '01FF'},
    'inputs_run': '08FF',                          # word 0; its bits 11-8 follow the key switch
    # input bits that are on while the drives are on
    'drives': {'24': '1000', '26': '0020', '48': 'FE00'},
    'gain': [2.25, -2.25, -2.25, 1.0],             # counts/s per unit of the setpoint, per axis
    'tau': 0.01,                                   # time constant of the drives in s
    'marks_mm': 100,                               # distance of the reference marks
    'spindle_and_gearbox': None,                   # models for 4B092; null = only with that program
}


def config():
    c = dict(DEFAULTS)
    if CONFIG.exists():
        own = json.loads(CONFIG.read_text(encoding='utf-8'))
        unknown = set(own) - set(DEFAULTS)
        if unknown:
            raise ValueError(f'{CONFIG}: unknown entries {", ".join(sorted(unknown))}')
        c.update(own)
    return c


def words(table):
    return {int(n): int(v, 16) for n, v in table.items()}


class GearBox:
    """Shift gearbox: flags M57.0-8 hold the wanted pattern of the position
    switches; a group reaches it after its shift motor ran for `seconds`."""
    GROUPS = (                                     # motor (bit of Q26), [(bit of M57, input word, bit)]
        (10, [(2, 24, 11), (1, 24, 14), (0, 25, 1)]),
        (9, [(5, 24, 2), (4, 24, 5), (3, 24, 8)]),
        (11, [(8, 26, 8), (7, 26, 11), (6, 26, 14)]),
    )

    def __init__(self, npc, seconds=0.4):
        self.npc, self.seconds = npc, seconds
        self.time = [0.0] * len(self.GROUPS)

    def tick(self, seconds):
        motors, wanted = self.npc.word(RAM_OUT, 26), self.npc.word(RAM_M, 57)
        for g, (motor, switches) in enumerate(self.GROUPS):
            self.time[g] = self.time[g] + seconds if motors >> motor & 1 else 0.0
            if self.time[g] >= self.seconds:
                self.time[g] = 0.0
                for m, word, bit in switches:
                    set_bit(self.npc, word, bit, wanted >> m & 1)


class Spindle:
    """Spindle drive: ready (I25.8) after Q26.5, turning (I26.1) after Q26.0 (M4) or Q26.2 (M3)."""

    def __init__(self, npc, ready=0.3, start=0.5):
        self.npc, self.ready, self.start = npc, ready, start
        self.on_time = self.run_time = 0.0

    def tick(self, seconds):
        self.on_time = self.on_time + seconds if self.npc.word(RAM_OUT, 26) >> 5 & 1 else 0.0
        self.run_time = self.run_time + seconds if self.direction() else 0.0
        set_bit(self.npc, 25, 8, self.on_time >= self.ready)
        set_bit(self.npc, 26, 1, self.run_time >= self.start)

    def direction(self):
        """1 = M4, -1 = M3, 0 = stands."""
        q = self.npc.word(RAM_OUT, 26)
        return 1 if q & 1 else -1 if q & 4 else 0


def set_bit(npc, word, bit, on):
    v = npc.get_input(word)
    npc.set_input(word, v | 1 << bit if on else v & ~(1 << bit))


class Run:
    """Runs the control, holds the key switch and notes stops of the axis control."""

    def __init__(self, system, key='RUN'):
        self.s = system
        self.key_switch = key
        self.errors = []                           # [(slice, internal error code)]
        self.on_slices = None                      # optional callable(system) between two steps, returns the next step
        self.chunk = 16                            # slices per step
        if system.version == '7.07':
            system.nrp.breakpoints(system.nrp.ERROR_ENTRIES)

    def error_code(self):
        return int.from_bytes(self.s.global_ram[ERROR_CODE:ERROR_CODE + 2], 'big')

    def step(self, slices=16):
        s = self.s
        s.npc.io_mem[0] = KEY_SWITCH[self.key_switch]
        board, reason = s.run(slices)
        if reason == 'breakpoint' and board is s.nrp:
            board.breakpoints(())
            s.run(1)
            self.errors.append((s.slice, self.error_code()))
            if len(self.errors) < 64:
                board.breakpoints(board.ERROR_ENTRIES)
        elif reason != 'slice':
            raise RuntimeError(f'{board.name} stopped at {board.pc:x}: {board.error or reason}')
        if self.on_slices:
            self.chunk = self.on_slices(s) or 16

    def until(self, target):
        """Runs up to the slice `target`."""
        while self.s.slice < target:
            self.step(min(self.chunk, target - self.s.slice))

    def run(self, slices):
        self.until(self.s.slice + slices)

    def key(self, key, hold=3000, gap=6000):
        """Presses one key (name, character, code or position)."""
        pos = keymap.find(key)
        self.s.nbp.press(*pos)
        self.run(hold)
        self.s.nbp.release(*pos)
        self.run(gap)


def build(firmware, cmos=None, **options):
    """The control at power-on, with the machine connected and the drives off."""
    c = config()
    s = System(firmware, cmos, **options)
    s.config = c
    for column, switch in keymap.SWITCHES.items():
        s.nbp.press(*keymap.switch_position(column, switch['default']))
    s.npc.set_input(0, int(c['inputs_run'], 16))
    for n, v in words(c['inputs']).items():
        s.npc.set_input(n, v)
    axes = s.nrp.axes
    axes.gain, axes.tau = list(c['gain']), c['tau']
    step = c['marks_mm'] * COUNTS_PER_MM
    axes.marks = {k: [20 * COUNTS_PER_MM + i * step for i in range(-10, 10)] for k in range(3)} if step else {}
    s.spindle = None
    models = c['spindle_and_gearbox']
    if models or models is None and firmware.npm_set == '4B092':
        s.spindle = Spindle(s.npc)
        s.nrp.ticking += [GearBox(s.npc), s.spindle]
    return s


def set_drives(s, on):
    for n, bits in words(s.config['drives']).items():
        v = s.npc.get_input(n)
        s.npc.set_input(n, v | bits if on else v & ~bits)


def boot(firmware, cmos=None, drives=True, settle=10 * SECOND, **options):
    """Starts the control up to manual mode. Returns (System, Run)."""
    s = build(firmware, cmos, **options)
    r = Run(s)
    r.until(READY_AT[firmware.version])
    if drives:
        set_drives(s, True)
    r.run(settle)
    return s, r


def import_tape(firmware, tape, progress=None, patience=100_000):
    """Reads machine parameters (.TAP) into an empty control: key switch to KD,
    parameter transfer, read, start; then switches off. Returns the CMOS."""
    data = tape if tape.endswith(b'\x04') else tape + b'\x04'      # EOT ends the transfer
    s = build(firmware)
    r = Run(s)
    say = progress or (lambda text, part: None)
    boot_end = READY_AT[firmware.version] - 20000
    while s.slice < boot_end:
        r.run(2000)
        say('Steuerung startet', 0.3 * s.slice / boot_end)
    r.key_switch = 'KD'
    r.run(10000)
    for n in (7, 1, 3):
        r.key(f'Softkey {n}')
    duart, last, pos, idle = s.nsi.duart1, s.slice, 0, 0
    channel = duart.a
    while idle < 60000:
        if pos < len(data) and s.slice - last > patience:
            s.close()
            raise RuntimeError(f'Parameterdatei: V{firmware.version} nahm nur {pos} von {len(data)} Zeichen an. Passt die '
                               'Datei zu diesem Firmware-Stand? / Does the parameter file belong to this version?')
        if pos < len(data) and duart.op & 1 and channel.rx_en and not channel.rx:
            channel.receive(data[pos])
            pos, last = pos + 1, s.slice
            if pos % 500 == 0:
                say('Parameter werden eingelesen', 0.3 + 0.6 * pos / len(data))
        r.step(1)
        idle = idle + 1 if pos == len(data) else 0
    sealed = s.power_down()
    cmos = bytes(s.cmos)
    s.close()
    if not sealed:
        raise RuntimeError('Parameter: Die Steuerung hat beim Ausschalten nicht gespeichert / not saved at power-off')
    say('Parameter eingelesen', 1.0)
    return cmos
