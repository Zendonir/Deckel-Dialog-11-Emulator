"""Recognises the EPROM dumps in the firmware folder and prepares them.

The emulator contains no firmware. Every user puts the dumps of the EPROMs of
the own control into firmware/<BOARD>/<CHIP>/. File names do not matter: known
dumps (V7.07 and V4.274B) are recognised by their SHA-256 (firmware_ids.json
holds hashes and names only). Unknown dumps are taken over by their folder, with
a warning. The two versions are never mixed.
"""
import hashlib
import json
import os
import re
from pathlib import Path


def _home():
    """Folder of firmware/, machine/ and data/: the repository, or for the version
    installed by the setup a folder of the user. D11_HOME overrides both."""
    program = Path(__file__).resolve().parents[1]
    if os.environ.get('D11_HOME'):
        return Path(os.environ['D11_HOME']).resolve()
    if (program / 'installed.txt').exists() and os.environ.get('LOCALAPPDATA'):
        return Path(os.environ['LOCALAPPDATA']) / 'Dialog 11 Emulator'
    return program


ROOT = _home()
FIRMWARE = ROOT / 'firmware'
VERSIONS = ('7.07', '4.274B')
OWN = 'eigen'                                    # version label of unknown dumps
IDS = json.loads((Path(__file__).with_name('firmware_ids.json')).read_text(encoding='utf-8'))

# board: (description, chip size, {chip: IC position on the boards of V7.07}, more chips of V4.274B)
BOARDS = {
    'NPP': ('Hauptprozessor / main processor (68020)', 0x20000,
            dict(A='IC70', B='IC71', C='IC69', D='IC72', E='IC68', F='IC67', G='IC65', H='IC66',
                 I='IC78', K='IC79', L='IC77', M='IC80'), 'NOPQ'),
    'NGE': ('Grafik / graphics (68000)', 0x10000,
            dict(A='IC23', B='IC24', C='IC21', D='IC22', G='IC17', H='IC18', I='IC15', K='IC16',
                 N='IC11', O='IC12', P='IC09', Q='IC10'), ''),
    'NRP': ('Regelung / axis control (68000)', 0x10000, dict(A='IC102', B='IC103'), 'CD'),
    'NSI': ('Schnittstellen / interfaces (68000)', 0x10000, dict(A='IC51', B='IC52', C='IC53', D='IC54'), ''),
    'NBP': ('Bedienpult / operator panel (6809)', 0x4000, dict(IC10='IC10'), ''),
    'NPC': ('SPS-Prozessor / PLC processor (Z8002)', 0x8000, dict(D12='IC12', D13='IC13'), ''),
    'NPM': ('SPS-Anwenderprogramm / PLC user program', 0x8000, dict(IC1='IC1', IC2='IC2'), ''),
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def slots(board):
    """{chip: folder name}"""
    _, _, chips, extra = BOARDS[board]
    return {**{c: c if c == ic else f'{c}_{ic}' for c, ic in chips.items()}, **{c: c for c in extra}}


def required(version):
    return [(b, c) for b, (_, _, chips, extra) in BOARDS.items() if b != 'NPM'
            for c in list(chips) + (list(extra) if version == '4.274B' else [])] + [('NPM', 'IC1'), ('NPM', 'IC2')]


def normalize(data, size):
    """A smaller EPROM read as a larger type appears several times in the dump."""
    return data[:size] if len(data) > size and data == data[:size] * (len(data) // size) else data


def identify(data):
    """(data of the chip, [version, board, chip, npm_set]) or (data, None); also finds a chip read as a larger type."""
    for size in [len(data)] + sorted({b[1] for b in BOARDS.values()}, reverse=True):
        chip = normalize(data, size)
        known = IDS.get(sha256(chip))
        if known:
            return chip, known
    return data, None


class Firmware:
    """One complete EPROM set: chips {(board, chip): bytes}."""

    def __init__(self, version, npm_set, chips, notes=()):
        self.version = version
        self.npm_set = npm_set
        self.chips = chips
        self.notes = list(notes)
        self.mod = ''                                # tag of the loaded mods, '' = original

    def __getitem__(self, key):
        return self.chips[key]

    def lanes(self, board, high, low):
        """Two 8-bit EPROMs as one 16-bit image; high = even addresses."""
        a, b = self.chips[board, high], self.chips[board, low]
        if len(a) != len(b):
            raise ValueError(f'{board} {high}/{low}: different sizes')
        out = bytearray(2 * len(a))
        out[0::2], out[1::2] = a, b
        return bytes(out)

    # -- images as the processors see them --
    def npp(self):
        banks = ('DCBA', 'HGFE', 'MLKI', 'QPON') if self.version == '4.274B' else ('DCBA', 'HGFE', 'MLKI')
        out = bytearray()
        for bank in banks:
            part = bytearray(4 * 0x20000)
            for i, c in enumerate(bank):
                part[i::4] = self.chips['NPP', c]
            out += part
        return bytes(out)

    def nge(self):
        """The EPROM pairs hold their own address in the header."""
        out = bytearray(b'\xff' * 0x1a0000)
        for odd, even in ('AB', 'CD', 'GH', 'IK', 'NO', 'PQ'):
            pair = self.lanes('NGE', even, odd)
            a = int.from_bytes(pair[12:16], 'big') & ~0x1ffff
            if a + len(pair) > len(out):
                raise ValueError(f'NGE {odd}/{even}: invalid address in the header (chips swapped?)')
            out[a:a + len(pair)] = pair
        return bytes(out)

    def nsi(self):
        return {0x80000: self.lanes('NSI', 'B', 'A'), 0xa0000: self.lanes('NSI', 'D', 'C')}

    def nrp(self):
        banks = {0xe0000: self.lanes('NRP', 'B', 'A')}
        if self.version == '4.274B':
            banks[0xc0000] = self.lanes('NRP', 'D', 'C')
        return banks

    def npc(self):
        return self.lanes('NPC', 'D13', 'D12')

    def npm(self):
        """PLC user program; checks the header (sum, name or date field)."""
        image = self.lanes('NPM', 'IC2', 'IC1')
        w = [int.from_bytes(image[i:i + 2], 'big') for i in range(0, 30, 2)]
        total = sum(w[:14])
        if (total & 0xffff) + (total >> 16) != w[14] or not (
                self.npm_set in ('ctcaw19', '4B092')
                or re.fullmatch(rb'P[ 0-3][0-9][A-Z][a-z]{2}[0-9]{2}', image[0x28:0x30])):
            raise ValueError('NPM: header not valid (IC1 and IC2 swapped, or an unknown format)')
        return image

    def nbp(self):
        return self.chips['NBP', 'IC10'][-0x4000:]      # V4.274B: upper quarter of a 64 KiB EPROM

    def replaced(self, pairs):
        """Copy with chips replaced: {SHA-256 of the original: new bytes}."""
        chips, missing = dict(self.chips), set(pairs)
        for key, data in self.chips.items():
            h = sha256(data)
            if h in pairs:
                if len(pairs[h]) != len(data):
                    raise ValueError(f'{key[0]} {key[1]}: new image has a different size')
                chips[key] = pairs[h]
                missing.discard(h)
        if missing:
            raise ValueError(f'The mod does not belong to this firmware (V{self.version}): original '
                             + ', '.join(h[:12] + '…' for h in sorted(missing)) + ' not found')
        out = Firmware(self.version, self.npm_set, chips, self.notes)
        if pairs:
            out.mod = sha256(''.join(sorted(o + sha256(n) for o, n in pairs.items())).encode())[:12]
        return out


def _files(root):
    for p in sorted(Path(root).rglob('*')):
        if p.is_file() and p.suffix.lower() not in ('.txt', '.md') and not p.name.startswith('.'):
            yield p


def scan(root=FIRMWARE):
    """({(version, npm_set or '', board, chip): path}, [notes])"""
    found, notes = {}, []
    for p in _files(root):
        rel = p.relative_to(root)
        data = p.read_bytes()
        folder = rel.parts[0].upper() if len(rel.parts) > 1 else None
        slot = rel.parts[1].upper().split('_')[0] if len(rel.parts) > 2 else None
        known = identify(data)[1]
        if known:
            version, board, chip, npm = known
            if folder in BOARDS and (folder != board or slot in slots(board) and slot != chip):
                notes.append(f'{rel}: ist {board} Chip {chip} (der Inhalt zählt, nicht der Ordner)')
        elif folder in BOARDS and slot in slots(folder):
            board, chip, version, npm = folder, slot, OWN, OWN
            size = BOARDS[board][1]
            if len(normalize(data, size)) != size:
                notes.append(f'{rel}: {len(data)} Bytes, erwartet {size} - nicht verwendet')
                continue
            notes.append(f'{rel}: unbekannter Inhalt, laut Ordner {board} Chip {chip}')
        else:
            notes.append(f'{rel}: nicht erkannt; bitte in den Ordner des Chips legen')
            continue
        key = (None if board == 'NPM' else version, npm if board == 'NPM' else '', board, chip)
        if key in found:
            if known is None:
                notes.append(f'{rel}: für {board} Chip {chip} gibt es schon {found[key].name} - nicht verwendet')
            continue
        found[key] = p
    return found, notes


def missing(found, version, npm=None):
    """Chips without a dump for this version."""
    sets = npm_sets(found)
    npm = npm or (sets[0] if sets else '')
    return [(b, c) for b, c in required(version)
            if not ((None, npm, b, c) in found if b == 'NPM'
                    else (version, '', b, c) in found or (OWN, '', b, c) in found)]


def npm_sets(found):
    """Complete PLC user programs, the best known one first."""
    names = {k[1] for k in found if k[2] == 'NPM'}
    order = {'4B092': 0, OWN: 1, 'ctcaw19': 2}
    return sorted((n for n in names if all((None, n, 'NPM', c) in found for c in ('IC1', 'IC2'))),
                  key=lambda n: (order.get(n, 3), n))


def missing_text(lack):
    by = {}
    for b, c in lack:
        by.setdefault(b, []).append(c)
    return '; '.join(f'{b}: {", ".join(c)}' for b, c in by.items())


def load(version=None, npm=None, mods=(), root=FIRMWARE):
    """Firmware from the folder. version None: V7.07, or V4.274B if only that is complete."""
    from .mod_package import read_packages
    found, notes = scan(root)
    if version not in (None,) + VERSIONS:
        raise ValueError(f'unknown version {version}; possible: {", ".join(VERSIONS)}')
    for v in (version,) if version else VERSIONS:
        if not missing(found, v, npm):
            break
    else:
        lines = [f'V{v}: es fehlen / missing  {missing_text(missing(found, v, npm))}' for v in
                 ((version,) if version else VERSIONS)]
        raise FileNotFoundError('Firmware unvollständig / firmware incomplete\n  ' + '\n  '.join(lines)
                                + f'\nEPROM-Dumps ablegen in / put your EPROM dumps into: {root}')
    npm = npm or npm_sets(found)[0]
    chips = {}
    for b, c in required(v):
        p = found.get((None, npm, b, c)) if b == 'NPM' else found.get((v, '', b, c)) or found[OWN, '', b, c]
        chips[b, c] = normalize(p.read_bytes(), BOARDS[b][1])
    return Firmware(v, npm, chips, notes).replaced(read_packages(mods))


def make_folders(root=FIRMWARE):
    """Creates the folder tree with one short note per chip."""
    root = Path(root)
    for b, (text, size, chips, extra) in BOARDS.items():
        for c, name in slots(b).items():
            d = root / b / name
            d.mkdir(parents=True, exist_ok=True)
            ic = f', {chips[c]}' if c in chips and chips[c] != c else ''
            only = ' (nur / only V4.274B)' if c in extra else ''
            (d / 'LIESMICH.txt').write_text(
                f'{b} {text}\nChip {c}{ic}, {size // 1024} KiB{only}\n'
                'EPROM-Dump hier ablegen, Dateiname beliebig.\n'
                'Put the EPROM dump here, any file name.\n', encoding='utf-8', newline='\n')
