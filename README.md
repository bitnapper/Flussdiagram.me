# OSM River Fahrplan

Modularer Python-Prototyp zur Erzeugung eines eigenständigen schematischen SVG-Flussfahrplans aus OpenStreetMap-Daten. Standard-Testfall ist die Oder (`Q445057`).

## Installation

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

## Nutzung

```bash
riverfahrplan Q445057 \
  --save-osm-json cache/oder-osm.json \
  --json-output oder.json \
  --svg-output oder.svg
```

Während des Laufs werden Query, Cache-Status, Overpass-Endpunkt und Verarbeitungsschritte angezeigt. Mit `--quiet` lässt sich diese Ausgabe abschalten; `Ctrl-C` bricht einen laufenden Abruf sauber ab.

Cache neu laden:

```bash
riverfahrplan Q445057 --refresh-cache
```

Cache vollständig umgehen:

```bash
riverfahrplan Q445057 --no-cache
```

Vorhandene Rohdaten ohne Netzwerk verarbeiten:

```bash
riverfahrplan Q445057 --input-json cache/oder-osm.json
```

## Architektur

```text
separate Overpass-Queries
        ↓
Download + optionaler Cache
        ↓
OSM-Rohdaten
        ↓
Graph / hydrologische Interpretation
        ↓
River-JSON
        ↓
Standalone-SVG
```

Die Overpass-Abfragen liegen separat in `queries/`. Der Cache enthält die Rohantworten und ist von den Queries getrennt. Die erzeugte SVG benötigt kein JavaScript, keine externe CSS-Datei und keine externen Daten.

## Aktuelle Grenzen

Die Bestimmung von Mündung und Hauptlauf ist derzeit heuristisch. Direkt angeschlossene Gewässer erster Ordnung werden berücksichtigt. Komplexe Deltas, Bifurkationen und geometrische Kreuzungen ohne gemeinsamen OSM-Node sind weitere Ausbauschritte.
