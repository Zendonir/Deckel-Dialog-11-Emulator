"""Starts the original and a changed firmware side by side and compares them:
stops, errors of the axis control, screen, CMOS, use of missing memory."""
import json
import multiprocessing
from pathlib import Path

from . import firmware as F
from . import machine, screen, state


def _session(job):
    fw, cmos, slices = job
    s = machine.build(fw, cmos)
    r = machine.Run(s)
    stop = None
    try:
        while s.slice < slices:
            r.run(min(2000, slices - s.slice))
            if s.slice == machine.READY_AT[fw.version]:
                machine.set_drives(s, True)
    except RuntimeError as e:
        stop = str(e)
    return dict(slices=s.slice, stop=stop, errors=[c for _, c in r.errors], error_code=r.error_code(),
                beyond_ram={b.name: b.beyond_ram()[:20] for b in s.boards if b.beyond_ram()},
                instructions={b.name: b.instructions for b in s.boards},
                pixels=bytes(screen.compose(s)), cmos=bytes(s.cmos))


def differences(a, b, gap=16):
    """[(first address, last address)] of the changed ranges."""
    out = []
    for i in range(len(a)):
        if a[i] != b[i]:
            if out and i - out[-1][1] <= gap:
                out[-1][1] = i
            else:
                out.append([i, i])
    return [tuple(x) for x in out]


def picture(a, b):
    """Original, mod and the changed pixels in red, side by side."""
    w, rows = screen.WIDTH, []
    for y in range(screen.HEIGHT):
        p, q = a[y * w:(y + 1) * w], b[y * w:(y + 1) * w]
        rows.append(p + b'\x07' * 8 + q + b'\x07' * 8 + bytes(16 if x != z else 0 for x, z in zip(p, q)))
    return screen.png(b''.join(rows), screen.PALETTE + [(255, 0, 0)], 3 * w + 16)


def check(version, npm, mods, out, slices=200000):
    original, changed = F.load(version, npm), F.load(version, npm, mods)
    cmos = state.load(original)
    with multiprocessing.get_context('spawn').Pool(2) as pool:
        a, b = pool.map(_session, [(original, cmos, slices), (changed, cmos, slices)])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    pa, pb = a.pop('pixels'), b.pop('pixels')
    (out / 'compare.png').write_bytes(picture(pa, pb))
    ranges = differences(a.pop('cmos'), b.pop('cmos'))
    report = dict(version=original.version, mod=changed.mod, start='data' if cmos else 'empty', original=a, changed=b,
                  same_screen=pa == pb, cmos_changes=[f'{x:04x}-{y:04x}' for x, y in ranges[:100]],
                  ok=(not b['stop'] or bool(a['stop'])) and b['errors'] == a['errors'] and not b['beyond_ram'])
    (out / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def text(r):
    a, b = r['original'], r['changed']
    lines = [f'V{r["version"]}, {b["slices"]} Zeitscheiben, CMOS {"aus data/" if r["start"] == "data" else "leer"}',
             f'Halt:              Original {a["stop"] or "nein"} | Mod {b["stop"] or "nein"}',
             f'Fehler Regelung:   Original {a["errors"] or "keine"} | Mod {b["errors"] or "keine"}',
             f'Bildschirm:        {"gleich" if r["same_screen"] else "anders (siehe compare.png)"}',
             f'CMOS:              {len(r["cmos_changes"])} geänderte Bereiche']
    for board, places in b['beyond_ram'].items():
        lines.append(f'ACHTUNG {board}: der Mod benutzt Speicher, den die Karte nicht hat: {", ".join(places[:4])}')
    return '\n'.join(lines + ['Ergebnis: ' + ('in Ordnung' if r['ok'] else 'FEHLER')])
