"""Keys of the operator panel as (column, line, bit) of the key matrix.

Found by trying every position with firmware V7.07. A name with '?' is a guess
from the effect. code = column * 24 + line * 8 + bit.
"""


def code(column, line, bit):
    return column * 24 + line * 8 + bit


def position(c):
    column, rest = divmod(c, 24)
    return (column,) + divmod(rest, 8)


def _rows(*rows):
    return {ch: (column, line, first + i) for column, line, first, chars in rows for i, ch in enumerate(chars)}


CHARS = _rows((7, 0, 2, 'VWXYZ*'), (8, 0, 0, 'OPQRSTU='), (8, 1, 0, '-0.'), (9, 0, 0, 'HIJKLMN:'),
              (9, 1, 0, '123'), (10, 0, 0, 'ABCDEFG>'), (10, 1, 0, '456'), (11, 0, 0, '%;'),
              (11, 0, 3, '/,'), (11, 0, 6, '[('), (11, 1, 0, '789'))

FUNCTIONS = {
    'Shift': (7, 0, 0), 'Enter': (7, 1, 2), 'Leer': (8, 1, 7),
    'Cursor rechts': (7, 1, 0), 'Cursor links': (8, 1, 5), 'Cursor hoch': (9, 1, 5), 'Cursor ab': (7, 1, 6),
    'Pos1': (7, 1, 5), 'Löschen': (10, 1, 7), 'Einfügen': (10, 1, 4),
    'Help': (9, 1, 4), 'Info': (11, 1, 6), 'DIA': (10, 1, 6), 'Mode': (11, 1, 5), 'Exit': (11, 1, 7),
    'Grafik': (10, 1, 5),
    'Anzeige': (13, 1, 5), 'Programmlauf': (13, 1, 6), 'Programmieren': (13, 1, 7),
    **{f'Softkey {i + 1}': (13, 0, i) for i in range(8)},
}

# Machine keys: evaluated by the PLC, active while held (drives on).
MACHINE_KEYS = {
    'X+': (1, 0, 2), 'X-': (1, 0, 4), 'Y+': (2, 0, 4), 'Y-': (0, 0, 2), 'Z+': (0, 0, 3), 'Z-': (2, 0, 3),
    'NC-Start': (0, 1, 2), 'NC-Stop': (0, 1, 1), 'Kühlmittel': (0, 1, 0),
    'Spindel M4': (2, 0, 7), 'Spindel M3': (2, 1, 0), 'Spindel Halt': (1, 0, 7),
}

KEYS = {**FUNCTIONS, **CHARS, ' ': FUNCTIONS['Leer'], '\n': FUNCTIONS['Enter'], **MACHINE_KEYS}

# Coded rotary switches: exactly one bit of the column is on.
SWITCHES = {
    4: dict(name='Vorschub %', default=16,
            values=[0, 1, 2, 3, 4, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100, 105, 110, 115, 120]),
    5: dict(name='Eilgang?', default=22, values=[f'Stufe {i + 1}' for i in range(23)]),
    6: dict(name='Spindel %', default=15,
            values=[50, 50, 50, 50, 50, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120]),
}


def find(key):
    """Position of a key given by name, character, code or position."""
    if isinstance(key, tuple):
        return key
    if isinstance(key, int):
        return position(key)
    if key in KEYS:
        return KEYS[key]
    if key.upper() in KEYS:
        return KEYS[key.upper()]
    raise KeyError(f'unknown key {key!r}')


def switch_position(column, pos):
    if column not in SWITCHES or not 0 <= pos < len(SWITCHES[column]['values']):
        raise ValueError('unknown switch position')
    return (column,) + divmod(pos, 8)


class KeyQueue:
    """Presses keys one after the other in machine time; Shift goes down first."""
    HOLD, GAP, LEAD = 3000, 2000, 1500           # slices

    def __init__(self):
        self.waiting = []                        # [(key position, shift)]
        self.phases = []                         # [(slices left, keys held)]
        self.held = set()

    def add(self, pos, shift=False):
        self.waiting.append((pos, shift))

    def _hold(self, panel, keys):
        for k in self.held - keys:
            panel.release(*k)
        for k in keys - self.held:
            panel.press(*k)
        self.held = set(keys)

    def clear(self, panel):
        self.waiting, self.phases = [], []
        self._hold(panel, set())

    def advance(self, panel, slices):
        """Sets the keys and returns how many slices may run until the next change."""
        if self.phases and self.phases[0][0] <= 0:
            self.phases.pop(0)
        if not self.phases and self.waiting:
            pos, shift = self.waiting.pop(0)
            extra = {FUNCTIONS['Shift']} if shift else set()
            self.phases = ([[self.LEAD, extra]] if shift else []) + [[self.HOLD, extra | {pos}], [self.GAP, set()]]
        self._hold(panel, self.phases[0][1] if self.phases else set())
        n = min(slices, self.phases[0][0]) if self.phases else slices
        if self.phases:
            self.phases[0][0] -= n
        return n

    @property
    def busy(self):
        return bool(self.waiting or self.phases)
