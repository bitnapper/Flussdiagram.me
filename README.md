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

Nur die eigentlichen Debug-Bezeichner wie `OSM way 123` und `OSM node 456` sind mit den entsprechenden Objekten auf `openstreetmap.org` verlinkt. Namen, Kilometerangaben und reguläre Beschriftungen bleiben normaler Text.

Der Debug-Modus verändert weder Klassifikation noch Geometrie. Er ergänzt ausschließlich Identifikatoren und Rohinformationen in der SVG-Ausgabe.

## SVG-Darstellung

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts. Ein zusätzlicher Untertitel wird derzeit bewusst nicht ausgegeben.

Einfache Zu- und Abflüsse werden waagerecht auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Die Labels enthalten weder „Zufluss“ noch „Abfluss“; bei benannten Ästen erscheinen nur Name und Flusskilometer, bei unbenannten nur der Flusskilometer. Die zuvor verwendeten Richtungsdreiecke wurden wieder entfernt, weil sie die Darstellung zu stark überladen haben.

Zu- und Abfluss werden weiterhin bewusst aus der Richtung des OSM-Ways abgeleitet. Bei Gewässern soll die Node-Reihenfolge der Fließrichtung folgen:

- endet der Way am Hauptlauf, wird er als **Zufluss** interpretiert;
- beginnt der Way am Hauptlauf, wird er als **Abfluss** interpretiert;
- berührt ein Way den Hauptlauf an mindestens zwei Stellen, wird er als **Seitenarm** zwischen dem ersten und letzten Hauptlaufkontakt dargestellt.

Diese Auswertung ist absichtlich nicht „fehlertolerant“ im Sinne einer automatischen Plausibilitätskorrektur. Ist ein Gewässer in OSM entgegen seiner tatsächlichen Fließrichtung gemappt, soll sich dieser Datenfehler auch im erzeugten Fahrplan zeigen. Die Darstellung kann damit zugleich zur Qualitätskontrolle der OSM-Daten dienen.

Ein Anschluss mitten in einem einzelnen Way ist derzeit nicht eindeutig. In diesem Sonderfall bleibt vorerst eine einfache Heuristik anhand der Way-Aufteilung bestehen; solche Fälle sollten als Hinweis verstanden werden, die OSM-Topologie zu prüfen.

Unbenannte Zu- und Abflüsse erhalten keinen Ersatznamen aus `waterway=*`. Der `waterway=*`-Typ wird nur im Debug-Modus angezeigt.

### Seitenarme

Seitenarme werden vorerst schematisch als Ausleitung, paralleler Verlauf und Wiedereinmündung gezeichnet. Haben sie keinen eigenen Namen oder tragen lediglich denselben Namen wie der Hauptfluss, erscheint kein zusätzliches Flusslabel; die Geometrie selbst genügt dann als Kennzeichnung.

Die OSM-Modellierung von Seitenarmen ist wesentlich komplexer als diese erste Darstellung. Insbesondere sind für spätere Ausbaustufen mindestens folgende Fälle zu unterscheiden:

- ein Fluss teilt sich tatsächlich in zwei gleichwertige Arme; dann müsste auch der schematische Hauptlauf selbst aufgesplittet werden;
- ein sauber als Seitenarm erfasster Verlauf ist Bestandteil derselben Wasserweg-Relation;
- ein abzweigendes Gewässer ist ein eigenständiges Gewässer, idealerweise mit eigener Relation, kann aus mehreren Ways bestehen und selbst weitere Seitenarme oder Wegpunkte besitzen.

Diese Fälle werden derzeit noch nicht vollständig als eigener Teilgraph modelliert. Die aktuelle vereinfachte Behandlung soll deshalb nicht als endgültiges hydrologisches Modell verstanden werden.

### Wegpunkte und Ereignisse

Wehre, Furten und andere Punktereignisse werden als typisierte SVG-Symbole dargestellt. Die Art des Ereignisses steckt in CSS-Klassen wie `event-weir`, `event-ford`, `event-dam`, `event-mouth` oder `event-source`. Die Flusskilometermarke wird immer angezeigt; ein Textlabel erscheint nur, wenn das OSM-Objekt einen Eigennamen besitzt.

Quelle und Mündung werden als eigene Endpunktsymbole dargestellt. Im Tooltip heißen sie schlicht „Quelle“ bzw. „Mündung“. An der Mündung versucht das Modell zusätzlich, das aufnehmende Gewässer zu bestimmen. Ein lineares aufnehmendes Gewässer wird waagerecht durch den Mündungspunkt gezeichnet und sein Name unterhalb der `0.0 km`-Marke angezeigt. Soweit sich aus der OSM-Way-Richtung eine Fließrichtung bestimmen lässt, wird sie am Mündungsgewässer dargestellt; daraus ergibt sich zugleich, ob der dargestellte Fluss orografisch links oder rechts einmündet.

Bei einem See, Teich, Stausee, einer sonstigen Gewässerfläche oder dem Meer wird stattdessen eine richtungslose Gewässerfläche dargestellt. Die Anschluss-Abfrage berücksichtigt dafür auch `natural=water`, `water=*`, Wasser-Multipolygone und `natural=coastline`, soweit sie über die am Hauptlauf berührten OSM-Ways erreichbar sind.

Alle sichtbaren Beschriftungen werden in einer einzigen Textzeile ausgegeben, um vertikale Überlagerungen durch mehrzeilige Labels zu vermeiden.

Die frühere pauschale Beschriftung „Verzweigung“ allein aufgrund eines Graphgrades > 2 wurde entfernt, weil daraus keine verlässliche hydrologische Bedeutung folgt.

### CSS und SVG-Struktur

Die SVG-Ausgabe ist so strukturiert, dass Darstellungselemente möglichst gezielt über CSS und stabile IDs angepasst werden können. Beispiele:

- `#main-stem`, `.river`, `.main-stem`
- `#branch-way-<OSM-ID>`, `.branch-object`, `.branch-tributary`, `.branch-distributary`, `.branch-side-stream`
- `#event-node-<OSM-ID>`, `.event-object`, `.event-object-weir`, `.event-object-ford`; die eigentlichen Symbole tragen zusätzlich `.event-weir`, `.event-ford`, `.event-mouth`, `.event-source` usw.
- `#mouth-receiver-…`, `.mouth-receiver`, `.mouth-receiver-line`, `.receiver-area`, `.receiver-bank-left`, `.receiver-bank-right`
- `#legend`, `.legend-text`, `.legend-title`
- `.debug`, `.debug-link`, `.debug-way-id`, `.debug-node-id`

Die Trennung zwischen Objektgruppen und Symbolklassen ist bewusst: CSS-Eigenschaften wie `stroke` und `stroke-width` der Symbole dürfen nicht auf Textbeschriftungen vererbt werden.

Die Legende verwendet für ihre Symbole dieselben Ereignis- und Gewässerklassen wie der eigentliche Verlauf. Dadurch wirken CSS-Anpassungen an einem Objekttyp automatisch auch auf seine Darstellung in der Legende. Die Legende führt die tatsächlich vorkommenden Objektarten einzeln auf.

Eine spätere Option für ein gemeinsames externes Stylesheet ist vorgesehen. Standard soll weiterhin eingebettetes CSS für eigenständige SVG-Dateien bleiben; optional könnte eine erzeugte Kartenserie stattdessen auf dieselbe externe CSS-Datei verweisen.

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

Die Overpass-Abfragen liegen separat in `queries/`. Der Cache enthält die Rohantworten und ist von den Queries getrennt. Die erzeugte SVG benötigt derzeit kein JavaScript, keine externe CSS-Datei und keine externen Daten.

## Tests

```bash
pytest
```

Die Tests arbeiten mit lokalen Fixtures und benötigen kein Netzwerk.

## Aktuelle Grenzen

Die Bestimmung von Mündung und Hauptlauf ist derzeit heuristisch. Direkt angeschlossene Gewässer erster Ordnung werden berücksichtigt. Komplexe Deltas, echte Aufspaltungen des Hauptlaufs, verschachtelte bzw. mehrteilige Seitenarm-Teilgraphen und geometrische Kreuzungen ohne gemeinsamen OSM-Node sind weitere Ausbauschritte.

Für später ist außerdem Internationalisierung vorgesehen: Zahlenformat und Dezimaltrennzeichen sollen über eine Locale gesteuert werden können, und bei mehrsprachigen OSM-Namen soll eine gewünschte Sprachvariante (`name:de`, `name:en` usw.) auswählbar sein. Das ist derzeit noch nicht implementiert.
