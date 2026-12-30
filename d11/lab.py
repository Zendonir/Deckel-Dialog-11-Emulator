"""Helpers to operate the control from Python: scripts, tests, AI agents.

    from d11 import lab
    s, r = lab.boot()                               # about a minute; drives on, manual mode
    lab.reference_all(s, r)
    lab.enter_program(s, r, 1, ['G0 X0', 'G0 X-10', 'M30'])
    lab.select_program(s, r, 1)
    lab.start(s, r)
    lab.position(s), lab.run_state(s)
    lab.screenshot(s, 'bild.png')

Variants from one state, without a new start (Linux/macOS):

    lab.fork_all(s, r, {'X+': lambda s, r: ..., 'X-': lambda s, r: ...})
"""
import os

from . import firmware as _firmware
from . import machine, screen, state
from .machine import COUNTS_PER_MM, set_drives                              # noqa: F401
from .npc import RAM_M, RAM_OUT

_KEEP = object()


def boot(version=None, mods=(), cmos=_KEEP, **options):
    """Starts the control with the saved CMOS (data/), or with `cmos` (None = empty).
    Nothing is written to data/."""
    fw = _firmware.load(version, mods=mods)
    return machine.boot(fw, state.load(fw) if cmos is _KEEP else cmos, **options)


# -- operating --
def key(s, r, k, hold=3000, gap=6000):
    r.key(k, hold, gap)


def shift(s, r, k, gap=6000):
    """Shift together with a key."""
    from .keymap import FUNCTIONS
    s.nbp.press(*FUNCTIONS['Shift'])
    r.run(1500)
    r.key(k, gap=0)
    s.nbp.release(*FUNCTIONS['Shift'])
    r.run(gap)


def type_text(s, r, text, gap=3000):
    for ch in text:
        r.key(ch, gap=gap)


def reference_all(s, r, axes=3):
    """Manual mode: reference travel of the axes, one after the other."""
    r.key('Softkey 8')
    r.key('Softkey 1')
    for i in range(axes):
        r.key(f'Softkey {i + 1}')
        r.key('NC-Start', gap=70000)


def enter_program(s, r, number, lines):
    """Types a new main program with the blocks N10, N20, ..."""
    r.key('Programmieren', gap=9000)
    r.key('Softkey 1', gap=9000)
    type_text(s, r, str(number))
    r.key('Enter', gap=12000)
    for line in lines:
        type_text(s, r, line)
        r.key('Enter', gap=12000)


def select_program(s, r, number, block=10):
    """Program run: selects the program. V7.07: with a search run to `block`;
    blocks up to and including this one are only computed, not executed."""
    r.key('Programmlauf', gap=9000)
    r.key('Softkey 5', gap=15000)
    if s.version == '4.274B':
        type_text(s, r, str(number))
        for _ in range(3):
            r.key('Enter', gap=9000)
        s.program_ran = False
        return
    for text in (number, block, block):
        type_text(s, r, str(text))
        r.key('Enter', gap=15000)
    r.key('Enter', gap=15000)


def start(s, r, gap=20000):
    r.key('NC-Start', gap=gap)


# -- looking inside --
def position(s):
    """Positions of the measuring systems in mm since power-on."""
    return [p / COUNTS_PER_MM for p in s.nrp.axes.pos]


def nc_position(s):
    """Actual positions as the axis control holds them, in mm."""
    return [int.from_bytes(s.nrp.ram[a:a + 4], 'big', signed=True) / COUNTS_PER_MM
            for a in range(0x2734, 0x2734 + 0x200, 0x80)]


def run_state(s):
    """Program run: 0 none, 3 selected, halted or ended, 5 ready, 7 running, 8 finished
    (V4.274B: 8 only if it was asked while the program was running, otherwise 5)."""
    if s.version == '7.07':
        v = s.npp.peek(0x45c858, 2)
        return v if v <= 8 else 0            # still the memory test after power-on
    if s.npp.peek(0x407c08, 2) != 2:
        return 0
    started, moving = s.global_ram[0x1ca10], s.global_ram[0x1ca11]
    s.program_ran = getattr(s, 'program_ran', False) or bool(started)
    return 7 if moving else 3 if started else 8 if s.program_ran else 5


def M(s, n):
    return s.npc.word(RAM_M, n)


def Q(s, n):
    return s.npc.word(RAM_OUT, n)


def I(s, n):                                                                # noqa: E743
    return s.npc.get_input(n)


def screenshot(s, path):
    screen.save(s, path)


def fork_all(s, r, jobs, show=print):
    """{name: function(s, r)} each in its own process from the present state."""
    running, results = {}, {}
    for name, job in jobs.items():
        rd, wr = os.pipe()
        pid = os.fork()
        if not pid:
            os.close(rd)
            try:
                out = str(job(s, r))
            except Exception as e:
                out = f'{type(e).__name__}: {e}'
            with open(wr, 'wb') as f:
                f.write(out.encode())
            os._exit(0)
        os.close(wr)
        running[name] = pid, rd
    for name, (pid, rd) in running.items():
        with open(rd, 'rb') as f:
            results[name] = f.read().decode()
        os.waitpid(pid, 0)
        if show:
            show(name, '|', results[name])
    return results
