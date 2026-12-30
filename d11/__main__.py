"""python -m d11 - start the emulator in the browser, and other commands."""
import argparse
import sys
import webbrowser
from pathlib import Path

from . import __version__
from . import firmware as F


def web(a):
    from . import webui
    if webui.running(a.port):
        print(f'läuft schon / already running: http://127.0.0.1:{a.port}/')
        if not a.no_browser:
            webbrowser.open(f'http://127.0.0.1:{a.port}/')
        return 0
    options = {k: getattr(a, k) for k in ('version', 'npm', 'serial', 'baud') if getattr(a, k) is not None}
    if a.mod:
        options['mods'] = [str(Path(m).resolve()) for m in a.mod]
    emu = webui.Emulator(options, a.fast)
    fw = emu.firmware
    if fw:
        for n in fw.notes:
            print('Hinweis:', n)
        print(f'Firmware V{fw.version}' + (f' mit Mod {fw.mod}' if fw.mod else '') + f', SPS-Programm {fw.npm_set}')
    else:
        print(emu.problem)

    def opened(url):
        print(f'\n  {url}\n\nBeenden und Speichern: Strg+C / Ctrl+C', flush=True)
        if not a.no_browser:
            webbrowser.open(url)
    webui.serve(emu, a.host, a.port, opened)


def driver(a):
    from . import setup
    setup.prepare()
    setup.use_com_port()
    print('COM-Port bereit / COM port ready')
    return 0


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
    from . import machine, setup, state
    tape = a.tape or setup.tape()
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
                   'com (Windows, eigener COM-Port), COM<n> (Windows, virtuelles Paar), pty (Linux) oder TCP-Port')
    p.add_argument('--baud', type=int, help='Tempo zu --serial (Vorgabe 9600)')
    p.add_argument('--fast', action='store_true', help='schneller als die Maschine laufen, wenn der PC es kann')
    p.set_defaults(run=web)
    p = sub.add_parser('driver', help='Windows: Treiber für den eigenen COM-Port installieren und einschalten')
    p.set_defaults(run=driver)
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
