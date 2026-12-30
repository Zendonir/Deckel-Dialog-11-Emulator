# Dialog 11 Emulator

Emulator der CNC-Steuerung Dialog 11 (Firmware V7.07 und V4.274B) für Windows und Linux. Die Original-Firmware aus den
eigenen EPROMs läuft auf nachgebildeten Prozessoren; bedient wird im Browser.

[English](#english)

**Keine Firmware enthalten.** Jeder verwendet die EPROM-Inhalte der eigenen Steuerung. Kein Produkt der Hersteller der
Steuerung oder der Maschine und nicht mit ihnen verbunden; Namen dienen nur der Beschreibung.

## Starten

1. [Python](https://www.python.org/downloads/) ab 3.9 (64 Bit), weitere Pakete sind nicht nötig.
2. Die EPROM-Inhalte in den Ordner `firmware/` legen, je Chip ein Unterordner, z. B. `firmware/NPP/A_IC70/`.
   Der Dateiname ist egal, bekannte Inhalte werden erkannt.
3. Falls vorhanden: die Parameterdatei der Maschine (`.TAP`) in `machine/` legen. Sie muss zum Firmware-Stand passen.
4. Windows: `start.bat`, Linux: `./start.sh`. Der Browser öffnet sich.

Unter Linux wird beim ersten Start einmal kompiliert, dafür ist ein C++-Compiler nötig (`sudo apt install g++`).
Die `.TAP`-Datei wird beim ersten Start von selbst eingelesen (einige Minuten), ohne KD-Modus von Hand. Danach gilt
der gespeicherte Stand; eine geänderte Datei liest **Parameter neu einlesen** ein (sichtbar, wenn ausgeschaltet).

Was fehlt noch? `python -m d11 scan`

| Ordner | Karte | EPROMs |
|---|---|---|
| `NPP` | Hauptprozessor | 12 × 128 KiB (V4.274B: 16) |
| `NGE` | Grafik | 12 × 64 KiB |
| `NRP` | Regelung | 2 × 64 KiB (V4.274B: 4) |
| `NSI` | Schnittstellen | 4 × 64 KiB |
| `NBP` | Bedienpult | 1 × 16 KiB |
| `NPC` | SPS-Prozessor | 2 × 32 KiB |
| `NPM` | SPS-Programm der Maschine | 2 × 32 KiB |

Beide Firmware-Stände können gleichzeitig im Ordner liegen, sie werden nie vermischt. Auswahl: `--version 4.274B`.

## Bedienen

- Tasten mit der Maus oder der PC-Tastatur; F1–F8 sind die Softkeys, Shift wirkt auf die nächste Taste.
- Nach dem Einschalten warten, bis das Bild steht (etwa 40 s Maschinenzeit), dann **Antriebe I**.
- Achs- und Spindeltasten wirken, solange sie gedrückt sind.
- **Ausschalten und speichern** sichert Programme, Werkzeuge und Parameter in `data/` (auch Strg+C im Fenster).
  Wird nur das Fenster geschlossen, gehen die Änderungen verloren.

| Befehl | |
|---|---|
| `python -m d11` | Bedienung im Browser |
| `python -m d11 --mod Paket.zip` | mit einem Paket des [Firmware-Modders](https://zendonir.github.io/Deckel-Dialog-11-Firmware-Mod/), eigener Speicherstand |
| `python -m d11 check --mod Paket.zip` | Original und Mod vergleichen |
| `python -m d11 import` | Parameter neu einlesen |
| `python -m d11 --serial pty` | virtueller COM-Port (siehe unten) |
| `python -m d11 shot bild.png` | starten und Bildschirm speichern |

Für eigene Skripte und KI-Assistenten: [AGENTS.md](AGENTS.md).

### Virtueller COM-Port

Damit sprechen andere Programme mit der Steuerung im Emulator wie mit der Maschine an „Gerät 1“.

- **Linux:** `./start.sh --serial pty`, das andere Programm öffnet `data/serial`.
- **Windows:** Ein virtuelles Port-Paar ist nötig, zum Beispiel mit [com0com](https://sourceforge.net/projects/com0com/)
  (eigenes Programm mit Treiber, nicht Teil dieses Projekts; ob Windows 11 den Treiber annimmt, hängt vom System ab).
  Beispiel mit dem Paar COM10/COM11: `start.bat --serial COM10`, das andere Programm öffnet COM11.
- **Programme mit TCP:** `--serial 8124`, dann `127.0.0.1` Port 8124.

Tempo wie 9600 Baud, anders mit `--baud 19200`; Datenbits und Parität des Programms spielen keine Rolle. Nur für Programme auf dem PC gedacht, nicht für ein Kabel zur
Maschine.

## Grenzen

Die Karten sind aus dem Verhalten der Firmware nachgebildet, nicht aus Schaltplänen. Zeiten sind Näherungen; Achsen,
Antriebe, Spindel und Getriebe sind einfache Modelle. Ein Ergebnis im Emulator ersetzt keine Prüfung an der Maschine.
Der Emulator verbindet sich mit keiner echten Maschine.

## Lizenz

[MIT](LICENSE). Übernommene Teile: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## English

Emulator of the Dialog 11 CNC control (firmware V7.07 and V4.274B) for Windows and Linux. The original firmware from
your own EPROMs runs on emulated processors and is operated in the browser.

**No firmware included.** Use the EPROM contents of your own control. Not a product of, and not affiliated with, the
makers of the control or the machine; names are used for description only.

1. Install [Python](https://www.python.org/downloads/) 3.9 or newer (64 bit); no further packages.
2. Put your EPROM dumps into `firmware/`, one folder per chip, e.g. `firmware/NPP/A_IC70/`. Any file name.
3. If you have it, put the parameter file of the machine (`.TAP`) into `machine/`. It must
   fit the firmware version.
4. Windows: `start.bat`, Linux: `./start.sh` (needs `g++` once, at the first start).

The `.TAP` file is read automatically at the first start (some minutes), no KD mode needed. **Read parameters again**
appears while the control is switched off.

Virtual COM port for other programs ("device 1"): Linux `./start.sh --serial pty`, then open `data/serial`. Windows:
install a virtual port pair such as [com0com](https://sourceforge.net/projects/com0com/), start with
`start.bat --serial COM10` and open the other end, e.g. COM11. TCP: `--serial 8124`. For programs only, not for a cable
to a machine.

`python -m d11 scan` shows what is missing. Wait for the screen (about 40 s of machine time), then switch the drives on
with **I**. **Switch off and save** keeps programs, tools and parameters in `data/`.

The boards are modelled from the behaviour of the firmware, not from schematics. A result in the emulator does not
replace a test on the machine. The emulator never connects to a real machine.
