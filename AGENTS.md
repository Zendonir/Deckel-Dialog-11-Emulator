# Working with this repository (AI agents and scripts)

Emulator of the Dialog 11 CNC control. Python standard library only plus one native library (`native/`, CPU cores).

## Rules

- Never commit firmware, machine parameters or saved states (`firmware/`, `machine/`, `data/` are ignored by git; only
  the notes in them are tracked). No firmware bytes or texts in code, tests or documents; hashes are fine.
- Keep V7.07 and V4.274B independent of each other. Addresses of one version do not hold for the other.
- Offline only: no connection to real machines.
- Mark what is assumed about the hardware.
- `README.md` and `README.en.md` say the same; pictures for each language in `docs/img/`.
- Third-party code stays in `native/m68k` (Musashi), `native/z8000` and `d11/web/static`; keep the notices.

## Layout

| File | Content |
|---|---|
| `d11/firmware.py` | recognises the dumps (`firmware_ids.json`), images per processor |
| `d11/system.py` | all boards and the time base: 1 slice = 250 µs, 4000 slices = 1 s |
| `d11/boards.py`, `npc.py`, `nbp.py` | 680x0 boards, PLC processor (Z8002), operator panel (6809) |
| `d11/chips/` | peripheral chips |
| `d11/machine.py` | key switch, drives, axes, spindle, gearbox; `boot()`, `Run`, `import_tape()` |
| `d11/lab.py` | operating helpers for scripts |
| `d11/setup.py` | sorts uploaded files (EPROMs, `.TAP`, mods), settings in `data/settings.json` |
| `d11/usb_com.py`, `com_driver.py` | own COM port on Windows: USB serial adapter in software, driver usbip-win2 |
| `installer/` | Windows setup: `python installer/build.py` (NSIS), result in `build/` |
| `d11/webui.py`, `web/` | browser interface and HTTP interface |
| `d11/serial_port.py` | serial port "device 1" as virtual serial port, COM port or TCP |
| `d11/mod_package.py`, `mod_check.py` | firmware mods: load, compare with the original |
| `native/build.py` | builds the library; `--windows` cross-builds the DLL with MinGW-w64 |

## Python

```python
from d11 import lab
s, r = lab.boot()                       # saved state from data/; about a minute; writes nothing
lab.reference_all(s, r)                 # reference travel X, Y, Z
lab.enter_program(s, r, 1, ['G0 X0', 'G0 X-10', 'M30'])
lab.select_program(s, r, 1)
lab.start(s, r)
r.run(20000)                            # 5 s of machine time
print(lab.position(s), lab.run_state(s))
lab.screenshot(s, 'build/bild.png')     # look at the picture to read the screen
```

- Keys: `r.key('Softkey 1')`, `r.key('X+', hold=8000)`; names in `d11/keymap.py` (`KEYS`).
- `lab.boot(version='4.274B')`, `lab.boot(mods=['paket.zip'])`, `lab.boot(cmos=None)` (empty memory).
- `lab.fork_all(s, r, {...})` runs variants from one state in parallel (not on Windows).
- PLC: `lab.I(s, 24)`, `lab.Q(s, 26)`, `lab.M(s, 57)`; `s.npc.set_input(word, value)`.
- Boards `s.npp`, `s.nge`, `s.nsi`, `s.nrp`: `peek(address, size)`, `reg('PC')`, `history(50)`, `disasm(pc, 10)`,
  `breakpoints([pc])`, `watch(first, last)` then `watch_hit()`. `r.run()` raises an error when a board stops;
  `s.run(slices)` returns `(board, 'breakpoint' | 'watch' | 'error')` instead.
- `s.npp.unknown`: accesses without a device; `beyond_ram()`: use of memory the card does not have.
- Serial port "device 1": `s.nsi.duart1.a.sink = callable(byte)`, `s.nsi.duart1.a.receive(byte)`; one byte per character
  time, only when `not s.nsi.duart1.a.rx`.
- `machine.boot(...)` with `parts=25` gives finer timing between the boards (slower).

## HTTP (while `python -m d11 --no-browser` runs)

```
curl http://127.0.0.1:8011/status                      # "mode": "on"; ready from about "seconds": 40
curl -o bild.png http://127.0.0.1:8011/screen.png
curl -X POST 'http://127.0.0.1:8011/drives?on=1'
curl -X POST 'http://127.0.0.1:8011/key?name=Softkey%201'
curl -X POST 'http://127.0.0.1:8011/type?text=G0%20X10'
curl -X POST 'http://127.0.0.1:8011/power?on=0'        # switch off and save
```

All requests: top of `d11/webui.py`.

Another folder for firmware, machine data and states: environment variable `D11_HOME`.

## Tests

`python -m unittest discover -s tests` runs without firmware; the tests with firmware start on their own when
`firmware/` is complete. After changes in `native/` also rebuild the DLL (`python native/build.py --windows`).

New version: number in `d11/__init__.py`, build the setup, copy it to
`download/Dialog-11-Emulator_Setup.exe`.
