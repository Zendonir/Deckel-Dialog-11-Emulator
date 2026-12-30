# Dialog 11 Emulator

Emulator der CNC-Steuerung Dialog 11 (Firmware V7.07 und V4.274B) für Windows und Linux. Die Original-Firmware aus den
eigenen EPROMs läuft auf nachgebildeten Prozessoren; bedient wird im Browser.

[English](#english)

**Keine Firmware enthalten.** Jeder verwendet die EPROM-Inhalte der eigenen Steuerung. Kein Produkt der Hersteller der
Steuerung oder der Maschine und nicht mit ihnen verbunden; Namen dienen nur der Beschreibung.

## Starten

**Windows:** Den [Installer](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe)
laden und ausführen (Windows 10/11, 64 Bit). Er bringt alles mit, auch Python, und fragt nur für den COM-Port
nach Administratorrechten. Er ist nicht signiert; meldet sich Windows SmartScreen, auf „Weitere Informationen“ und „Trotzdem ausführen“ klicken.
Geprüft ist er bisher nur unter Wine, nicht auf einem echten Windows-PC.

**Linux:** Repository laden, `./start.sh` ausführen. Nötig sind Python ab 3.9 und für den ersten Start ein C++-Compiler
(`sudo apt install g++`).

Der Browser öffnet sich. Beim ersten Mal erscheint **Einrichten**: die EPROM-Dateien (auch als ZIP) und, falls
vorhanden, die Parameterdatei der Maschine (`.TAP`) auf das Feld ziehen, dann einschalten. Bekannte EPROM-Inhalte
werden erkannt und einsortiert, der Dateiname ist egal; bei unbekannten fragt die Seite nach dem Chip.

Die `.TAP`-Datei muss zum Firmware-Stand passen. Sie wird beim ersten Einschalten von selbst eingelesen (einige
Minuten), ohne KD-Modus von Hand. Danach gilt der gespeicherte Stand; eine geänderte Datei liest **Einschalten,
Parameter neu einlesen** ein.

Alle Dateien liegen unter Linux im Repository, bei der Windows-Installation in `%LOCALAPPDATA%\Dialog 11 Emulator`
(Startmenü: Datenordner). Von Hand geht es auch: EPROM-Inhalte nach `firmware/`, je Chip ein Unterordner, die `.TAP`
nach `machine/`.

Welche EPROMs nötig sind:

| Ordner | Karte | EPROMs |
|---|---|---|
| `NPP` | Hauptprozessor | 12 × 128 KiB (V4.274B: 16) |
| `NGE` | Grafik | 12 × 64 KiB |
| `NRP` | Regelung | 2 × 64 KiB (V4.274B: 4) |
| `NSI` | Schnittstellen | 4 × 64 KiB |
| `NBP` | Bedienpult | 1 × 16 KiB |
| `NPC` | SPS-Prozessor | 2 × 32 KiB |
| `NPM` | SPS-Programm der Maschine | 2 × 32 KiB |

Beide Firmware-Stände können gleichzeitig da sein, sie werden nie vermischt. Auswahl unter **Einrichten**.

## Bedienen

- Tasten mit der Maus oder der PC-Tastatur; F1–F8 sind die Softkeys, Shift wirkt auf die nächste Taste.
- Nach dem Einschalten warten, bis das Bild steht (etwa 40 s Maschinenzeit), dann **Antriebe I**.
- Achs- und Spindeltasten wirken, solange sie gedrückt sind.
- **Ausschalten und speichern** sichert Programme, Werkzeuge und Parameter in `data/` (auch Strg+C im Fenster).
  Erst danach das Emulator-Fenster schließen.
- **Einrichten** (nur ausgeschaltet): Firmware-Stand, SPS-Programm, Mod-Pakete des
  [Firmware-Modders](https://zendonir.github.io/Deckel-Dialog-11-Firmware-Mod/), serielle Schnittstelle. Jeder Mod hat
  einen eigenen Speicherstand.

Befehle für die Eingabezeile (Repository):

| Befehl | |
|---|---|
| `python -m d11` | Bedienung im Browser |
| `python -m d11 --mod Paket.zip` | mit einem Mod-Paket starten |
| `python -m d11 check --mod Paket.zip` | Original und Mod vergleichen |
| `python -m d11 import` | Parameter neu einlesen |
| `python -m d11 --serial pty` | virtueller COM-Port (siehe unten) |
| `python -m d11 shot bild.png` | starten und Bildschirm speichern |

Für eigene Skripte und KI-Assistenten: [AGENTS.md](AGENTS.md).

### Virtueller COM-Port

Damit sprechen andere Programme mit der Steuerung im Emulator wie mit der Maschine an „Gerät 1“.

Unter **Einrichten** eintragen, oder beim Start mit `--serial`:

- **Windows:** Der Installer richtet den COM-Port mit ein (Auswahl „COM-Port für andere Programme“), sonst **COM-Port
  einrichten** klicken. Dabei wird einmal der von Microsoft signierte USB-Treiber
  [usbip-win2](https://github.com/vadimgrn/usbip-win2) geladen; Windows fragt nach Administratorrechten. Danach
  erscheint beim Einschalten ein COM-Port, seine Nummer steht oben in der Zeile. Das andere Programm öffnet genau
  diesen Port. Er besteht, solange das Emulator-Fenster offen ist.
  Geprüft ist der Port bisher mit dem USB-Treiber von Linux, noch nicht unter Windows.
- **Linux:** `pty` eintragen, das andere Programm öffnet `data/serial`.
- **Programme mit TCP:** eine Port-Nummer wie `8124` eintragen, das andere Programm verbindet sich mit `127.0.0.1`.

Tempo wie 9600 Baud, anders einstellbar; Datenbits und Parität des Programms spielen keine Rolle. Nur für Programme auf
dem PC gedacht, nicht für ein Kabel zur Maschine.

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

**Windows:** download and run the [setup](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe). It
brings everything, Python included, and asks for administrator rights for the COM port only. It is not signed; if SmartScreen appears, choose
"More info" and "Run anyway". So far it is tested with Wine only, not on a real Windows PC. **Linux:** `./start.sh` in the repository (Python 3.9 or newer, once `g++`).

The browser opens with **Set up**: drop your EPROM dumps (ZIP is fine) and, if you have it, the parameter file of the
machine (`.TAP`) there, then switch on. Known dumps are recognised by content. The `.TAP` file must fit the firmware
version; it is read automatically at the first start (some minutes).

Wait for the screen (about 40 s of machine time), then switch the drives on with **I**. **Switch off and save** keeps
programs, tools and parameters.

Virtual COM port for other programs ("device 1"): on Windows the setup installs it (or **Set up COM port** on the page;
driver [usbip-win2](https://github.com/vadimgrn/usbip-win2), administrator rights once). After switching on, open the COM
number shown at the top in your program. So far tested with the USB driver of Linux, not yet on Windows. Linux: `pty`, then open `data/serial`. TCP: a port number such as `8124`. For programs only, not for a cable to
a machine.

The boards are modelled from the behaviour of the firmware, not from schematics. A result in the emulator does not
replace a test on the machine. The emulator never connects to a real machine.
