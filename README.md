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

Im Debug-Modus werden bei Punktereignissen die **OSM-Node-IDs** eingeblendet. Bei Zu-/Abflüssen und Seitenarmen erscheinen zusätzlich die **OSM-Way-ID** und der Anschluss-Node; bei Seitenarmen außerdem der Wiedereinmündungs-Node. Bei Gewässerästen werden im Debug-Modus außerdem Rohinformationen wie `waterway=*` und vorhandene `ref=*`-Tags ergänzt.

Der Debug-Modus verändert weder Klassifikation noch Geometrie. Er ergänzt ausschließlich Identifikatoren und Rohinformationen in der SVG-Ausgabe.

## SVG-Darstellung

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts.

Alle dargestellten OSM-Objekte sind im SVG mit dem entsprechenden Objekt auf `openstreetmap.org` verlinkt. Punktereignisse verlinken auf den OSM-Node, Gewässeräste auf den OSM-Way.

Einfache Zu- und Abflüsse werden waagerecht auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Ein kleines Dreieck auf der Linie zeigt die Fließrichtung: zum Hauptlauf beim Zufluss, vom Hauptlauf weg beim Abfluss. Dadurch bleibt die Darstellung kreuzungsarm, ohne die Unterscheidung zwischen Zu- und Abfluss zu verlieren.

Zu- und Abfluss werden bewusst aus der Richtung des OSM-Ways abgeleitet. Bei Gewässern soll die Node-Reihenfolge der Fließrichtung folgen:

- endet der Way am Hauptlauf, wird er als **Zufluss** interpretiert;
- beginnt der Way am Hauptlauf, wird er als **Abfluss** interpretiert;
- berührt ein Way den Hauptlauf an mindestens zwei Stellen, wird er als **Seitenarm** zwischen dem ersten und letzten Anschluss dargestellt.

Diese Auswertung ist absichtlich nicht „fehlertolerant“ im Sinne einer automatischen Plausibilitätskorrektur. Ist ein Gewässer in OSM entgegen seiner tatsächlichen Fließrichtung gemappt, soll sich dieser Datenfehler auch im erzeugten Fahrplan zeigen. Die Darstellung kann damit zugleich zur Qualitätskontrolle der OSM-Daten dienen.

Ein Anschluss mitten in einem einzelnen Way ist derzeit nicht eindeutig. In diesem Sonderfall bleibt vorerst eine einfache Heuristik anhand der Way-Aufteilung bestehen; solche Fälle sollten als Hinweis verstanden werden, die OSM-Topologie zu prüfen.

Unbenannte Zu- und Abflüsse erhalten keinen Ersatznamen aus `waterway=*`. Sichtbar bleiben nur ihre funktionale Kennzeichnung als Zu- bzw. Abfluss und die Flusskilometermarke. Der `waterway=*`-Typ wird nur im Debug-Modus angezeigt.

Seitenarme werden als Ausleitung, paralleler Verlauf und Wiedereinmündung gezeichnet. Haben sie keinen eigenen Namen oder tragen lediglich denselben Namen wie der Hauptfluss, erscheint kein zusätzliches Flusslabel. Im normalen Modus genügt dann die Geometrie selbst; Debug-Informationen können weiterhin eingeblendet werden.

Wehre, Furten und andere Punktereignisse werden als typisierte SVG-Symbole dargestellt. Die Art des Ereignisses steckt in CSS-Klassen wie `event-weir`, `event-ford`, `event-dam`, `event-mouth` oder `event-source` und kann dadurch im eingebetteten CSS angepasst werden. Die Flusskilometermarke wird immer angezeigt; ein Textlabel erscheint nur, wenn das OSM-Objekt einen Eigennamen besitzt.

Quelle und Mündung werden als eigene, deutlichere Endpunktsymbole dargestellt. Ein fremder Waterway, der nur am Mündungsknoten des Ziel-Flusses anschließt, wird nicht mehr als normaler Zu- oder Abfluss gezeichnet; damit wird etwa der aufnehmende Fluss an der Mündung nicht fälschlich als Nebenast des Ziel-Flusses beschriftet.

Alle sichtbaren Beschriftungen werden in einer einzigen Textzeile ausgegeben, um vertikale Überlagerungen durch mehrzeilige Labels zu vermeiden.

Die frühere pauschale Beschriftung „Verzweigung“ allein aufgrund eines Graphgrades > 2 wurde entfernt, weil daraus keine verlässliche hydrologische Bedeutung folgt.

Das SVG enthält eine Legende für Hauptlauf, Fließrichtung bei Zu-/Abflüssen, parallele Seitenarme sowie die CSS-basierten Ereignis- und Endpunktsymbole.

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
