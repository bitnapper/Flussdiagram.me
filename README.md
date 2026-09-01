# OSM River Fahrplan

Modularer Python-Prototyp zur Erzeugung eines eigenständigen schematischen SVG-Flussfahrplans aus OpenStreetMap-Daten. Standard-Testfall ist die Oder (`Q445057`).

## Repository klonen und installieren

```bash
git clone git@github.com:bitnapper/osm-river-fahrplan.git
cd osm-river-fahrplan

python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

Danach kann das Programm direkt mit `riverfahrplan` aufgerufen werden.

## Nutzung

```bash
riverfahrplan Q445057 \
  --save-osm-json cache/oder-osm.json \
  --json-output oder.json \
  --svg-output oder.svg
```

Während des Laufs werden Query, Cache-Status, Overpass-Endpunkt und Verarbeitungsschritte angezeigt. Mit `--quiet` lässt sich diese Ausgabe abschalten; `Ctrl-C` bricht einen laufenden Abruf sauber ab.

Die Standardreihenfolge der Overpass-Endpunkte beginnt mit:

```text
https://overpass-api.de/api/interpreter
```

Weitere Endpunkte werden nur als Fallback verwendet.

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

## SVG-Darstellung

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts.

Einfache Zu- und Abflüsse werden auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Ein Gewässerabschnitt, der den Hauptlauf verlässt und später wieder einmündet, wird als paralleler Seitenarm zwischen den beiden Anschluss-Flusskilometern dargestellt.

Ein bekannter Zu-/Abfluss wird nicht zusätzlich pauschal als „Verzweigung“ beschriftet. Eine generische Verzweigung erscheint nur, wenn der Graph an dieser Stelle tatsächlich verzweigt und kein bereits erkannter Seitenast die Stelle erklärt.

Das SVG enthält eine Legende für Hauptlauf, Zu-/Abflüsse, parallele Seitenarme und Punktereignisse wie Wehr, Furt oder Quelle.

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

## Tests

```bash
pytest
```

Die Tests arbeiten mit lokalen Fixtures und benötigen kein Netzwerk.

## Aktuelle Grenzen

Die Bestimmung von Mündung und Hauptlauf ist derzeit heuristisch. Direkt angeschlossene Gewässer erster Ordnung werden berücksichtigt. Komplexe Deltas, verschachtelte Seitenarme und geometrische Kreuzungen ohne gemeinsamen OSM-Node sind weitere Ausbauschritte.
