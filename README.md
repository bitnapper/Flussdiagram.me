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

### Debug-Modus

Zum Abgleich der Darstellung mit OpenStreetMap kann das SVG mit OSM-IDs erzeugt werden:

```bash
riverfahrplan Q445057 --debug --svg-output oder-debug.svg
```

Im Debug-Modus werden bei Punktereignissen die **OSM-Node-IDs** eingeblendet. Bei Zu-/Abflüssen und Seitenarmen erscheinen zusätzlich die **OSM-Way-ID** und der Anschluss-Node; bei Seitenarmen außerdem der Wiedereinmündungs-Node. Damit lässt sich eine auffällige Stelle im Fahrplan direkt den zugrunde liegenden OSM-Objekten zuordnen.

Der Debug-Modus verändert weder Klassifikation noch Geometrie. Er ergänzt ausschließlich Identifikatoren in der SVG-Ausgabe.

## SVG-Darstellung

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts.

Einfache Zu- und Abflüsse werden auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Ein Gewässerabschnitt, der den Hauptlauf verlässt und später wieder einmündet, wird als paralleler Seitenarm zwischen den beiden Anschluss-Flusskilometern dargestellt.

Zu- und Abfluss werden bewusst aus der Richtung des OSM-Ways abgeleitet. Bei Gewässern soll die Node-Reihenfolge der Fließrichtung folgen:

- endet der Way am Hauptlauf, wird er als **Zufluss** interpretiert;
- beginnt der Way am Hauptlauf, wird er als **Abfluss** interpretiert;
- berührt ein Way den Hauptlauf an mindestens zwei Stellen, wird er als **Seitenarm** zwischen dem ersten und letzten Anschluss dargestellt.

Diese Auswertung ist absichtlich nicht „fehlertolerant“ im Sinne einer automatischen Plausibilitätskorrektur. Ist ein Gewässer in OSM entgegen seiner tatsächlichen Fließrichtung gemappt, soll sich dieser Datenfehler auch im erzeugten Fahrplan zeigen. Die Darstellung kann damit zugleich zur Qualitätskontrolle der OSM-Daten dienen.

Ein Anschluss mitten in einem einzelnen Way ist derzeit nicht eindeutig. In diesem Sonderfall bleibt vorerst eine einfache Heuristik anhand der Way-Aufteilung bestehen; solche Fälle sollten als Hinweis verstanden werden, die OSM-Topologie zu prüfen.

Die frühere pauschale Beschriftung „Verzweigung“ allein aufgrund eines Graphgrades > 2 wurde entfernt, weil daraus keine verlässliche hydrologische Bedeutung folgt.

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
