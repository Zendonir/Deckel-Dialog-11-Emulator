"""What the user brings along: EPROM dumps, machine parameters, mods - and the settings of the start.

add() sorts a file into the right folder by its content; ZIP files are unpacked.
Settings (data/settings.json): version, npm, mods, serial, baud.
"""
import io
import json
import os
import re
import sys
import zipfile

from . import firmware as F
from . import com_driver, mod_package, usb_com
from .state import DATA

DEFAULTS = {'version': None, 'npm': None, 'mods': [], 'serial': '', 'baud': 9600}
SETTINGS = DATA / 'settings.json'
MACHINE = F.ROOT / 'machine'
MODS = F.ROOT / 'mods'
LIMIT = 64 << 20                                 # bytes per upload, also unpacked


def prepare():
    """The folders of the user."""
    if not F.FIRMWARE.is_dir():
        F.make_folders()
    for d in (MACHINE, DATA):
        d.mkdir(parents=True, exist_ok=True)


def settings():
    out = dict(DEFAULTS)
    if SETTINGS.exists():
        own = json.loads(SETTINGS.read_text(encoding='utf-8'))
        out.update({k: v for k, v in own.items() if k in DEFAULTS})
    return out


def change(**new):
    """Checks and saves the given settings."""
    s = {**settings(), **new}
    if s['version'] not in (None,) + F.VERSIONS:
        raise ValueError('unknown version')
    s['baud'] = int(s['baud'])
    if not 50 <= s['baud'] <= 115200:
        raise ValueError('Baud: 50 - 115200')
    s['mods'] = [m for m in s['mods'] if m in mods()]
    s['serial'] = str(s['serial']).strip()
    if s['serial'].lower() != 'com':
        usb_com.unplug()
    DATA.mkdir(parents=True, exist_ok=True)
    new_file = SETTINGS.with_suffix('.new')
    new_file.write_text(json.dumps(s, indent=1), encoding='utf-8')
    os.replace(new_file, SETTINGS)
    return s


def use_com_port():
    """Installs the driver if needed (may take minutes) and switches the own COM port on."""
    com_driver.install()
    change(serial='com')


def mods():
    return sorted(p.name for p in MODS.glob('*.zip')) if MODS.is_dir() else []


def tape():
    files = sorted(p for p in MACHINE.iterdir() if p.suffix.lower() == '.tap')
    if len(files) > 1:
        raise ValueError('Mehrere .TAP-Dateien in machine/: bitte nur eine / only one .TAP file allowed')
    return files[0] if files else None


def remove_tape():
    """Takes the parameter file out of use; the file stays as .TAP.alt."""
    for p in [p for p in MACHINE.iterdir() if p.suffix.lower() == '.tap']:
        os.replace(p, p.with_name(p.name + '.alt'))


def remove_mod(name):
    if name in mods():
        (MODS / name).unlink()
        change()


def safe(name):
    """File name without folders and special characters."""
    return re.sub(r'[^\w. ()+-]', '_', name.replace('\\', '/').rsplit('/', 1)[-1]).strip(' .') or 'datei'


def add(name, data, place=None):
    """Takes over one file. place: (board, chip) for an unknown EPROM.
    Returns [{file, result: firmware|mod|tape|known|unknown|skipped|error, text}]; skipped: no EPROM of this control."""
    name = safe(name)
    if len(data) > LIMIT:
        return [_line(name, 'error', 'zu groß / too large')]
    if data[:4] == b'PK\x03\x04':
        return _zip(name, data)
    if name.lower().endswith('.tap'):
        remove_tape()
        MACHINE.mkdir(parents=True, exist_ok=True)
        (MACHINE / name).write_bytes(data)
        return [_line(name, 'tape', 'Maschinenparameter / machine parameters')]
    data, known = F.identify(data)
    if known:
        version, board, chip, npm = known
        label, text = version or npm, f'{board} {chip}, ' + (f'V{version}' if version else f'SPS {npm}')
    elif place:
        board, chip = place
        if board not in F.BOARDS or chip not in F.slots(board):
            raise ValueError('no such chip')
        size = F.BOARDS[board][1]
        if len(F.normalize(data, size)) != size:
            return [_line(name, 'error', f'{board} {chip}: {len(data)} Bytes, erwartet / expected {size}')]
        label, text = name.rsplit('.', 1)[0], f'{board} {chip}'
    else:
        fit = [f'{b} {c}' for b, (_, size, *_) in F.BOARDS.items() if len(F.normalize(data, size)) == size
               for c in F.slots(b)]
        if not fit:
            return [_line(name, 'skipped', '')]
        return [{**_line(name, 'unknown', f'{len(data)} Bytes'), 'places': fit}]
    folder = F.FIRMWARE / board / F.slots(board)[chip]
    folder.mkdir(parents=True, exist_ok=True)
    if any(p.is_file() and p.stat().st_size == len(data) and p.read_bytes() == data for p in folder.iterdir()):
        return [_line(name, 'known', text)]
    if not known:                                # an own dump replaces the earlier own one
        for p in folder.iterdir():
            if p.suffix == '.eigen':
                p.unlink()
    (folder / (f'{label}.bin' if known else f'{label}.eigen')).write_bytes(data)
    return [_line(name, 'firmware', text)]


def _zip(name, data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = [i for i in z.infolist() if not i.is_dir()]
            if sum(i.file_size for i in members) > LIMIT or len(members) > 2000:
                return [_line(name, 'error', 'zu groß / too large')]
            try:
                mod_package.read_package(io.BytesIO(data))
            except ValueError:
                pass
            else:
                name = name if name.lower().endswith('.zip') else name + '.zip'
                MODS.mkdir(parents=True, exist_ok=True)
                (MODS / name).write_bytes(data)
                change(mods=settings()['mods'] + [name] if name not in settings()['mods'] else settings()['mods'])
                return [_line(name, 'mod', 'Mod-Paket / mod package')]
            out = []
            for i in members:
                if not i.filename.lower().endswith(('.txt', '.md', '.json', '.pdf', '.jpg', '.png')):
                    out += add(i.filename, z.read(i))
            return out or [_line(name, 'error', 'nichts Brauchbares enthalten / nothing useful inside')]
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        return [_line(name, 'error', str(e))]


def _line(name, result, text):
    return dict(file=name, result=result, text=text)


def _missing(version, lack):
    """[{board, name: [German, English], chips, all}]"""
    out = {}
    for b, c in lack:
        name = F.BOARDS[b][0].split(' (')[0].split(' / ')
        out.setdefault(b, dict(board=b, name=name, chips=[]))['chips'].append(c)
    return [{**x, 'all': len(x['chips']) == sum(k == b for k, _ in F.required(version))} for b, x in out.items()]


def overview():
    """What is there and what is missing."""
    found, _ = F.scan()
    npm, notes, t = settings()['npm'], [], None
    try:
        t = tape()
    except ValueError as e:
        notes.append(str(e))
    return dict(versions={v: _missing(v, F.missing(found, v, npm)) for v in F.VERSIONS},
                present=[v for v in F.VERSIONS if any(k[0] in (v, F.OWN) for k in found)],
                npm_sets=F.npm_sets(found), notes=notes, tape=t and t.name, mods=mods(), settings=settings(),
                folder=str(F.ROOT), windows=sys.platform == 'win32', com=usb_com.available(), com_name=usb_com.Line.server and usb_com.com_name())
