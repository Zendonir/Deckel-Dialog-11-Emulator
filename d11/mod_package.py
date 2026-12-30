"""Loads packages of the Firmware-Modder into the emulated EPROMs.

https://github.com/Zendonir/Deckel-Dialog-11-Firmware-Mod creates a zip with the
changed EPROM images and LIESMICH.txt / README.txt. For every image the text
lists "SHA-256 neu/new" and "SHA-256 original"; the emulator replaces the chip
with that original. The files in firmware/ stay unchanged.
"""
import hashlib
import re
import zipfile

_NEW = re.compile(r'SHA-256 (?:neu|new):\s*([0-9a-f]{64})')
_ORIGINAL = re.compile(r'SHA-256 original:\s*([0-9a-f]{64})')


def read_package(path):
    """{SHA-256 of the original: new bytes}"""
    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n) for n in z.namelist() if not n.endswith('/')}
    text = next((d for n, d in files.items() if n.rsplit('/', 1)[-1] in ('LIESMICH.txt', 'README.txt')), None)
    if text is None:
        raise ValueError(f'{path}: no LIESMICH.txt/README.txt, not a mod package')
    images = {hashlib.sha256(d).hexdigest(): d for d in files.values()}
    pairs, new = {}, None
    for line in text.decode('utf-8', 'replace').splitlines():
        if m := _NEW.search(line):
            new = m[1]
        elif (m := _ORIGINAL.search(line)) and new:
            if new not in images:
                raise ValueError(f'{path}: image {new[:12]}… is listed but missing')
            pairs[m[1]] = images[new]
            new = None
    if not pairs:
        raise ValueError(f'{path}: lists no EPROM images')
    return pairs


def read_packages(paths):
    pairs = {}
    for p in paths:
        for o, d in read_package(p).items():
            if pairs.get(o, d) != d:
                raise ValueError(f'{p}: changes the same EPROM as another package; build one package with all mods')
            pairs[o] = d
    return pairs
