"""Keeps the battery-backed RAM (CMOS) between two runs: machine data, tools,
programs. One file per firmware version and mod in data/, with three backups."""
import os

from .firmware import ROOT
from .system import CMOS_SIZE

DATA = ROOT / 'data'


def path(firmware):
    return DATA / (f'V{firmware.version}' + (f'_mod_{firmware.mod}' if firmware.mod else '') + '.cmos')


def read(p):
    data = p.read_bytes()
    if len(data) != CMOS_SIZE:
        raise ValueError(f'{p}: not a CMOS file')
    return data


def load(firmware):
    """Saved content. A new mod starts with that of the original firmware."""
    p = path(firmware)
    for q in (p, DATA / f'V{firmware.version}.cmos'):
        if q.exists():
            return read(q)
    return None


def save(firmware, cmos):
    p = path(firmware)
    p.parent.mkdir(exist_ok=True)
    new = p.with_suffix('.new')
    new.write_bytes(bytes(cmos))
    backups = [p] + [p.with_suffix(f'.cmos.{i}') for i in (1, 2, 3)]
    if p.exists() and p.read_bytes() != bytes(cmos):
        for old, older in reversed(list(zip(backups, backups[1:]))):
            if old.exists():
                os.replace(old, older)
    os.replace(new, p)
    return p
