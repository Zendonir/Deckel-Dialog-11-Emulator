# Daten der eigenen Maschine / data of your own machine

Hier die Parameterdatei der eigenen Maschine (`.TAP`) ablegen. Sie wird beim ersten Start einmal eingelesen, danach
steht der Stand in `data/`. Neu einlesen: Knopf in der Oberfläche oder `python -m d11 import`.

Put the parameter file (`.TAP`) of your own machine here. It is read once at the first start, the result is kept in
`data/`. Read again: button in the browser or `python -m d11 import`.

## Andere Maschine: `config.json`

Die Vorgaben passen zum SPS-Programm 4B092. Für ein anderes SPS-Programm können die Eingänge und Achsen hier angepasst
werden; nur die abweichenden Einträge angeben (alle Einträge: `DEFAULTS` in `d11/machine.py`).

```json
{
  "inputs": {"24": "4005", "25": "4830"},
  "drives": {"24": "1000"},
  "gain": [2.25, -2.25, -2.25, 1.0],
  "spindle_and_gearbox": false
}
```

- `inputs`: Eingangsworte bei ausgeschalteten Antrieben (hexadezimal), alle anderen sind 0
- `drives`: Eingangsbits, die mit den Antrieben eingeschaltet werden
- `gain`: Achsgeschwindigkeit je Sollwert, Vorzeichen = Drehrichtung
