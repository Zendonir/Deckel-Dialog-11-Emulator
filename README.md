# Dialog 11 Emulator

**Deutsch** · [English](README.en.md)

Die CNC-Steuerung Dialog 11 auf dem PC: Die eigene Firmware (V7.07 oder V4.274B) läuft auf nachgebildeten Karten, mit
Bildschirm, Bedienpult und einer Maschine, die sich in 3D bewegt. Bedient wird im Browser, unter Windows und Linux.

![Der Emulator beim Abarbeiten eines Programms](docs/img/de/run.png)

**[Installer für Windows herunterladen](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe)**
(Windows 10/11, 64 Bit)

**Keine Firmware enthalten.** Jeder verwendet die EPROM-Inhalte der eigenen Steuerung. Kein Produkt der Hersteller der
Steuerung oder der Maschine und nicht mit ihnen verbunden; Namen dienen nur der Beschreibung.

[Was geht](#was-geht) · [Installieren](#installieren) · [Einrichten](#einrichten) · [Bedienen](#bedienen) ·
[Mods](#firmware-mods) · [COM-Port](#virtueller-com-port) · [Eingabezeile](#eingabezeile) · [Aufbau](#aufbau) ·
[Grenzen](#grenzen) · [Hilfe](#wenn-etwas-nicht-geht)

## Was geht

- **Programme** schreiben, ändern und abarbeiten; die Bahn erscheint in der 3D-Ansicht
- **Von Hand fahren**, Referenzpunkte anfahren, Spindel und Kühlmittel schalten, Vorschub und Drehzahl verstellen
- **Werkzeuge, Nullpunkte und Parameter** wie an der Steuerung bearbeiten; alles bleibt nach dem Ausschalten erhalten
- **Parameterdatei der Maschine** (`.TAP`) von selbst einlesen, ohne KD-Modus
- **Andere PC-Programme anschließen**, über einen virtuellen COM-Port wie an der Maschine
- **Firmware-Mods** ausprobieren und mit dem Original vergleichen, bevor ein EPROM gebrannt wird
- **SPS-Eingänge** einzeln schalten und den Zustand der Steuerung ansehen
- Beide Firmware-Stände nebeneinander, jeder mit eigenem Speicher

## Installieren

**Windows:** Den [Installer](https://github.com/Zendonir/Deckel-Dialog-11-Emulator/raw/main/download/Dialog-11-Emulator_Setup.exe)
laden und ausführen. Er bringt alles mit, auch Python, und fragt nur für den COM-Port nach Administratorrechten. Er ist
nicht signiert; meldet sich Windows SmartScreen, auf „Weitere Informationen“ und „Trotzdem ausführen“ klicken.

**Linux:** Repository laden und `./start.sh` ausführen. Nötig sind Python ab 3.9 und für den ersten Start ein
C++-Compiler (`sudo apt install g++`).

Der Browser öffnet sich mit der Oberfläche. Das Emulator-Fenster bleibt dabei offen.

## Einrichten

![Seite Einrichten](docs/img/de/setup.png)

1. Die EPROM-Dateien auf das Feld ziehen, einzeln oder als ZIP. Bekannte Inhalte werden erkannt und einsortiert, der
   Dateiname ist egal. Was nicht dazugehört, wird übersprungen. Passt ein
   unbekannter Inhalt zu einem fehlenden Chip, fragt die Seite nach dem Platz. Angezeigt wird, was zum Starten noch fehlt.
2. Falls vorhanden, die Parameterdatei der Maschine (`.TAP`) dazu. Sie muss zum Firmware-Stand passen.
3. **Einschalten.** Beim ersten Mal wird die Parameterdatei eingelesen, das dauert einige Minuten.

Danach gilt der gespeicherte Stand. Eine geänderte Datei liest **Einschalten, Parameter neu einlesen** ein; Programme
und Werkzeuge im Emulator sind danach weg. Ohne `.TAP` startet die Steuerung mit leerem Speicher.

Nötige EPROMs:

| Ordner | Karte | EPROMs |
|---|---|---|
| `NPP` | Hauptprozessor | 12 × 128 KiB (V4.274B: 16) |
| `NGE` | Grafik | 12 × 64 KiB |
| `NRP` | Regelung | 2 × 64 KiB (V4.274B: 4) |
| `NSI` | Schnittstellen | 4 × 64 KiB |
| `NBP` | Bedienpult | 1 × 16 KiB |
| `NPC` | SPS-Prozessor | 2 × 32 KiB |
| `NPM` | SPS-Programm der Maschine | 2 × 32 KiB |

Alle Dateien liegen unter Linux im Repository, unter Windows in `%LOCALAPPDATA%\Dialog 11 Emulator` (Startmenü:
Datenordner). Von Hand geht es auch: EPROM-Inhalte nach `firmware/`, je Chip ein Unterordner, die `.TAP` nach `machine/`.

## Bedienen

### Die Oberfläche

| Bereich | |
|---|---|
| Bildschirm | das Bild der Steuerung; darunter **F1–F8**, die Softkeys |
| Tastenfeld | mit der Maus oder der PC-Tastatur; Shift wirkt auf die nächste Taste |
| Schlüssel | RUN für den Betrieb, KD für den Kundendienst |
| Antriebe | **I** ein, **0** aus |
| Achsen, Spindel, Kühlmittel | wirken, solange die Taste gedrückt ist |
| Drehknöpfe | Vorschub, Eilgang und Spindel; Klick oder Mausrad |
| NC Start, Stop | Programm starten; Stop hält an, Start fährt weiter |
| 3D-Ansicht | Maschine und gefahrene Bahn, mit der Maus drehen und zoomen; oben links Messsystem und Anzeige der Steuerung |
| Achse von Hand | verschiebt eine Achse, als würde jemand am Handrad drehen |
| SPS-Eingänge, Zustand | aufklappbar, ganz unten |

Die Oberfläche folgt der Sprache des Browsers (Deutsch oder Englisch). Die Steuerung selbst wird auf ihrem Startbild mit
Softkey 1 umgestellt.

### Erster Durchlauf

1. **Einschalten** und warten, bis das Bild steht, etwa 40 s Maschinenzeit.
2. **Antriebe I**.
3. Referenzpunkte: Softkey 8, Softkey 1, dann je Achse Softkey 1, 2, 3 und **NC-Start**. Die Achswerte werden grün.

   ![Referenzpunkte angefahren](docs/img/de/reference.png)
4. Programm schreiben: **Prog.**, Softkey 1, Nummer, Enter, dann Satz für Satz.

   ![Programm am Bildschirm](docs/img/de/program.png)
5. Abarbeiten: **Prog.lauf**, Softkey 5, Programmnummer, Enter bis die Achsen wieder erscheinen, dann **NC-Start**.
6. **Ausschalten und speichern** sichert Programme, Werkzeuge und Parameter in `data/`. Erst danach das
   Emulator-Fenster schließen. Strg+C im Fenster speichert ebenfalls.

## Firmware-Mods

Pakete des [Firmware-Modders](https://zendonir.github.io/Deckel-Dialog-11-Firmware-Mod/) unter **Einrichten** auf das
Feld ziehen und ankreuzen. Die Dateien in `firmware/` bleiben unverändert, jeder Mod hat einen eigenen Speicherstand.

![Steuerung mit Mods](docs/img/de/mod.png)

`python -m d11 check --mod Paket.zip` startet Original und Mod nebeneinander und zeigt die Unterschiede.

## Virtueller COM-Port

Damit sprechen andere Programme mit der Steuerung im Emulator wie mit der Maschine an „Gerät 1“. Einzustellen unter
**Einrichten**:

- **Windows:** Der Installer richtet den COM-Port mit ein (Auswahl „COM-Port für andere Programme“), sonst **COM-Port
  einrichten** klicken. Dabei wird einmal der von Microsoft signierte USB-Treiber
  [usbip-win2](https://github.com/vadimgrn/usbip-win2) geladen; Windows fragt nach Administratorrechten. Nach dem
  Einschalten steht die COM-Nummer oben in der Zeile. Genau diesen Port öffnet das andere Programm. Er besteht, solange
  das Emulator-Fenster offen ist.
- **Linux:** `pty` eintragen, das andere Programm öffnet `data/serial`.
- **Programme mit TCP:** eine Port-Nummer wie `8124` eintragen, das andere Programm verbindet sich mit `127.0.0.1`.

Das Tempo entspricht 9600 Baud und ist einstellbar; Datenbits und Parität des Programms spielen keine Rolle. Nur für
Programme auf dem PC gedacht, nicht für ein Kabel zur Maschine.

## Eingabezeile

Im Repository:

| Befehl | |
|---|---|
| `python -m d11` | Bedienung im Browser |
| `python -m d11 --version 4.274B` | Firmware-Stand wählen |
| `python -m d11 --mod Paket.zip` | mit einem Mod-Paket starten |
| `python -m d11 --serial pty` | mit virtuellem COM-Port |
| `python -m d11 --fast` | so schnell, wie der PC kann |
| `python -m d11 scan` | zeigt, welche EPROMs erkannt sind und was fehlt |
| `python -m d11 import` | Parameter neu einlesen |
| `python -m d11 check --mod Paket.zip` | Original und Mod vergleichen |
| `python -m d11 shot bild.png` | starten und Bildschirm speichern |

Für eigene Skripte und KI-Assistenten gibt es eine Python- und eine HTTP-Schnittstelle: [AGENTS.md](AGENTS.md).

## Aufbau

Jede Karte rechnet mit ihrem eigenen Prozessor und führt die unveränderte Firmware aus. Alle Karten laufen im gleichen
Zeitraster von 250 µs und tauschen ihre Daten über den gemeinsamen Speicher aus.

| Karte | Aufgabe | Nachgebildet |
|---|---|---|
| NPP | Hauptprozessor | 68020, Zeitgeber, Uhr |
| NGE | Grafik | 68000, Grafikbaustein HD63484, Bildspeicher |
| NRP | Regelung | 68000, Zeitgeber, Sollwertausgabe, Messsysteme |
| NSI | Schnittstellen | 68000, serielle Schnittstellen |
| NPC | SPS | Z8002 mit dem SPS-Programm der Maschine |
| NBP | Bedienpult | 6809, Tasten und Schalter |
| Maschine | | Antriebe, Achsen, Spindel, Getriebe als einfache Modelle |

Andere Maschine oder anderes SPS-Programm: Eingänge und Achsen lassen sich in `machine/config.json` anpassen, siehe
[machine/LIESMICH.md](machine/LIESMICH.md).

## Grenzen

- Ein Ergebnis im Emulator ersetzt keine Prüfung an der Maschine. Zeiten sind Näherungen, die Maschine ist vereinfacht.
- Höchstens so schnell wie die echte Steuerung (außer mit `--fast`), auf schwachen PCs langsamer. Das aktuelle Tempo
  steht oben in der Zeile.
- Die Vorgaben passen zu drei Achsen mit Schaltgetriebe.
- Keine Verbindung zu einer echten Maschine.
- Der Windows-Installer ist bisher nur unter Wine geprüft, der COM-Port nur mit dem USB-Treiber von Linux.

## Wenn etwas nicht geht

| | |
|---|---|
| **Einschalten** ist grau | Unter **Einrichten** steht, welche EPROMs fehlen. |
| Einstellungen sind gesperrt | Zuerst **Ausschalten und speichern**. |
| Bild bleibt schwarz | Bis etwa 40 s Maschinenzeit warten; bei langsamem Tempo entsprechend länger. |
| Achsen fahren nicht | **Antriebe I** gedrückt? Schlüssel auf RUN? |
| Bahn läuft spiegelverkehrt | Unter der 3D-Ansicht **Richtung umkehren** für die Achse. |
| Keine 3D-Ansicht | Der Browser braucht WebGL; die Achswerte werden trotzdem angezeigt. |
| Parameter passen nicht | Gehört die `.TAP` zu diesem Firmware-Stand? Dann **Einschalten, Parameter neu einlesen**. |

## Lizenz

[MIT](LICENSE), Lizenztexte der Bibliotheken: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
