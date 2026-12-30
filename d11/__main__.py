"""python -m d11 - start the emulator in the browser, and other commands."""
import argparse
import sys
import webbrowser

from . import __version__
from . import firmware as F


def tape_file():
    files = sorted(p for p in (F.ROOT / 'machine').iterdir() if p.suffix.lower() == '.tap')
    if len(files) > 1:
        raise ValueError('Mehrere .TAP-Dateien in machine/: bitte nur eine / only one .TAP file allowed')
    return files[0] if files else None


def web(a):
    from . import state, webui
    fw = F.load(a.version, a.npm, a.mod)
    for n in fw.notes:
        print('Hinweis:', n)
    tape = tape_file()
    saved = state.load(fw) is not None
    print(f'Firmware V{fw.version}' + (f' mit Mod {fw.mod}' if fw.mod else '') + f', SPS-Programm {fw.npm_set}')
    print('Maschinendaten: ' + ('gespeicherter Stand aus data/' if saved else
                                f'{tape.name} wird einmalig eingelesen (einige Minuten)' if tape else
                                'keine (.TAP-Datei in machine/ ablegen)'))

    def opened(url):
        print(f'\n  {url}\n\nBeenden und Speichern: Strg+C / Ctrl+C', flush=True)
        if not a.no_browser:
            webbrowser.open(url)
    webui.serve(webui.Emulator(fw, tape, a.serial, a.baud, a.fast), a.host, a.port, opened)


def scan(a):
    found, notes = F.scan()
    for (version, npm, board, chip), p in sorted(found.items(), key=lambda x: (x[0][2], x[0][3], str(x[0][0]))):
        print(f'{board} {chip:4}  {"V" + version if version else "Satz " + npm:14}  {p.relative_to(F.FIRMWARE)}')
    for n in notes:
        print('Hinweis:', n)
    complete = False
    for v in F.VERSIONS:
        lack = F.missing(found, v)
        complete |= not lack
        print(f'V{v}: ' + ('vollständig / complete' if not lack else 'es fehlen / missing  ' + F.missing_text(lack)))
    return 0 if complete else 1


def import_tap(a):
    from . import machine, state
    tape = a.tape or tape_file()
    if tape is None:
        raise FileNotFoundError('keine .TAP-Datei in machine/')
    fw = F.load(a.version, a.npm, a.mod)
    last = [None]

    def show(message, part):
        if (message, int(part * 20)) != last[0]:
            last[0] = message, int(part * 20)
            print(f'{part:4.0%} {message}', flush=True)
    with open(tape, 'rb') as f:
        cmos = machine.import_tape(fw, f.read(), show)
    print('gespeichert:', state.save(fw, cmos))


def shot(a):
    from . import lab
    s, r = lab.boot(a.version, a.mod)
    lab.screenshot(s, a.file)
    print(a.file)


def check(a):
    from . import mod_check
    if not a.mod:
        raise ValueError('--mod fehlt / missing')
    r = mod_check.check(a.version, a.npm, a.mod, a.out, a.slices)
    print(mod_check.text(r))
    return 0 if r['ok'] else 1


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--version', choices=F.VERSIONS, help='Firmware-Stand (Vorgabe: der vollständige, zuerst 7.07)')
    common.add_argument('--mod', action='append', default=[], metavar='ZIP', help='Paket des Firmware-Modders laden')
    common.add_argument('--npm', metavar='SATZ', help='SPS-Anwenderprogramm, falls mehrere vorhanden sind')
    ap = argparse.ArgumentParser(prog='python -m d11', description=f'Dialog-11-Emulator {__version__}')
    sub = ap.add_subparsers(dest='command', metavar='BEFEHL')
    p = sub.add_parser('web', parents=[common], help='Bedienung im Browser (Vorgabe)')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8011)
    p.add_argument('--no-browser', action='store_true', help='Browser nicht öffnen')
    p.add_argument('--serial', metavar='ANSCHLUSS', help='serielle Schnittstelle "Gerät 1" für andere Programme: '
                   'pty (Linux), COM<n> (Windows, virtuelles Paar) oder TCP-Port')
    p.add_argument('--baud', type=int, default=9600, help='Tempo zu --serial (Vorgabe 9600)')
    p.add_argument('--fast', action='store_true', help='schneller als die Maschine laufen, wenn der PC es kann')
    p.set_defaults(run=web)
    p = sub.add_parser('scan', help='zeigt, welche EPROMs erkannt sind und was fehlt')
    p.set_defaults(run=scan)
    p = sub.add_parser('import', parents=[common], help='Maschinenparameter (.TAP) neu einlesen')
    p.add_argument('tape', nargs='?', help='Vorgabe: die .TAP-Datei in machine/')
    p.set_defaults(run=import_tap)
    p = sub.add_parser('shot', parents=[common], help='startet und speichert ein Bild des Bildschirms')
    p.add_argument('file', help='PNG-Datei')
    p.set_defaults(run=shot)
    p = sub.add_parser('check', parents=[common], help='Original und Mod im Emulator vergleichen')
    p.add_argument('--out', default='build/check')
    p.add_argument('--slices', type=int, default=200000)
    p.set_defaults(run=check)
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0].startswith('-') and argv[0] not in ('-h', '--help'):
        argv.insert(0, 'web')
    a = ap.parse_args(argv)
    try:
        return a.run(a)
    except (OSError, ValueError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
