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

Unbenannte Zuflüsse werden im SVG standardmäßig nicht gezeichnet. Für die Datenanalyse bleiben sie weiterhin im neutralen River-JSON erhalten. Zum Einblenden:

```bash
riverfahrplan Q445057 --show-unnamed-tributaries
```

Die Legende ist standardmäßig ausgeschaltet. Sie wird nur auf Wunsch erzeugt:

```bash
riverfahrplan Q445057 --legend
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

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts. Die Überschrift steht standardmäßig mittig über Quelle und Hauptachse. Ein zusätzlicher Untertitel wird bewusst nicht ausgegeben.

### Vertikale Kilometerskalierung

Punktereignisse und Anschlüsse werden linear nach ihrer Entfernung entlang des Hauptlaufgraphen positioniert. Für die interne SVG-Koordinate gilt:

```text
y(km) = oberer Rand + Diagrammhöhe × (1 - km / Hauptlauflänge)
```

Die Mündung liegt damit am unteren Ende der Hauptachse und die Quelle am oberen Ende. Die Diagrammhöhe beträgt mindestens 900 SVG-Einheiten und wächst mit der Gesamtzahl der Ereignisse und Nebenäste. Deshalb ist die Skala innerhalb eines SVG linear, zwischen verschiedenen erzeugten SVGs aber nicht konstant. Horizontale Astlängen sind rein schematisch und besitzen keinen geografischen Maßstab.

### Fließrichtung

Die Fließrichtung wird nicht textuell an jedem Gewässerast angegeben, sondern durch ein durchgehendes zweifarbiges Chevronmuster über die volle Breite der Gewässerlinie. Eine zusätzliche Randlinie wird nicht gezeichnet.

Der Hauptlauf zeigt die Fließrichtung von der Quelle zur Mündung. Zuflüsse zeigen mit ihren Chevrons zum Hauptlauf, Abflüsse vom Hauptlauf weg. Ein lineares Mündungsgewässer erhält dasselbe Muster, soweit seine Fließrichtung aus den OSM-Daten bestimmt werden kann. Zusätzliche Pfeilspitzen an den Linienenden werden nicht verwendet.

Die Fließmarkierung ist von der eigentlichen Gewässerlinie getrennt und besitzt eigene CSS-Klassen. Für den Hauptlauf lautet sie insbesondere `.flow-indicator-main-stem`. Soll der Hauptlauf ohne Chevron-Muster dargestellt werden, genügt im CSS beispielsweise:

```css
.flow-indicator-main-stem {
    display: none;
}
```

Alle übrigen Fließmarkierungen lassen sich entsprechend über `.flow-indicator`, `.flow-indicator-tributary`, `.flow-indicator-distributary` und `.flow-indicator-mouth-receiver` anpassen.

Farben und Abschnittsbreiten des Musters werden zentral im CSS festgelegt:

```css
.river,.branch,.mouth-receiver-line {
    stroke: #1769aa; /* erste Farbe */
}

.flow-chevron-band {
    stroke: #8fd0ee;          /* zweite Farbe */
    stroke-dasharray: 4 16;   /* Breite zweite Farbe, Breite erste Farbe */
}
```

Die überlagerte zweite Farbe wird auf exakt dieselbe Linienbreite wie das jeweilige Gewässer begrenzt. Dadurch bleibt das Muster bei Hauptlauf, Zu- und Abflüssen sowie beim linearen Mündungsgewässer randlos.

Einfache Zu- und Abflüsse werden waagerecht auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Falls diese Seite nicht sicher bestimmt werden kann, wählt der Renderer weiterhin eine schematische Seite; die Fließrichtung bleibt trotzdem eindeutig, weil ein Zufluss zum Hauptlauf und ein Abfluss vom Hauptlauf weg fließt.

Die Labels enthalten weder „Zufluss“ noch „Abfluss“. Bei benannten Ästen erscheinen nur Name und Flusskilometer. Unbenannte Zuflüsse werden standardmäßig ausgeblendet und können mit `--show-unnamed-tributaries` zugeschaltet werden. Unbenannte Abflüsse erhalten keinen Ersatznamen aus `waterway=*`; der Roh-Typ wird nur im Debug-Modus angezeigt.

Zu- und Abfluss werden weiterhin bewusst aus der Richtung des OSM-Ways abgeleitet. Bei Gewässern soll die Node-Reihenfolge der Fließrichtung folgen:

- endet der Way am Hauptlauf, wird er als **Zufluss** interpretiert;
- beginnt der Way am Hauptlauf, wird er als **Abfluss** interpretiert;
- verbindet ein zusammenhängender Nicht-Hauptlauf-Teilgraph genau zwei Stellen des Hauptlaufs, wird er als **Seitenarm** dargestellt.

Diese Auswertung ist absichtlich nicht „fehlertolerant“ im Sinne einer automatischen Plausibilitätskorrektur. Ist ein Gewässer in OSM entgegen seiner tatsächlichen Fließrichtung gemappt, soll sich dieser Datenfehler auch im erzeugten Fahrplan zeigen. Die Darstellung kann damit zugleich zur Qualitätskontrolle der OSM-Daten dienen.

Ein Anschluss mitten in einem einzelnen Way ist derzeit nicht eindeutig. In diesem Sonderfall bleibt vorerst eine einfache Heuristik anhand der Way-Aufteilung bestehen; solche Fälle sollten als Hinweis verstanden werden, die OSM-Topologie zu prüfen.

### Seitenarme

Seitenarme werden als zusammenhängende Gewässer-Teilgraphen außerhalb der Hauptlauf-Ways erkannt. Berührt eine solche Komponente den Hauptlauf an genau zwei Nodes, wird der kürzeste Gewässerpfad zwischen diesen Anschlüssen als ein Seitenarm modelliert. Er darf aus beliebig vielen der tatsächlich abgerufenen Ways bestehen. Eine passende `type=waterway`-Relation wird ergänzend für Name, `ref`, Gewässerart und Debug-Verknüpfung verwendet; die topologische Erkennung hängt aber nicht von einer Relation ab.

`connected_waterways.overpass` verfolgt verbundene Ways derzeit zwei Stufen über den unmittelbaren Hauptlaufkontakt hinaus. Wenn ein berührender Way Mitglied einer Wasserweg-Relation ist, werden außerdem alle Way-Mitglieder dieser Relation geladen. Das deckt kurze unrelationierte Way-Ketten und beliebig lange vollständig erfasste Relationen ab, ohne unbeschränkt das gesamte verbundene Gewässernetz abzurufen.

Lange Seitenarme werden schematisch als Ausleitung, paralleler Verlauf und Wiedereinmündung gezeichnet. Liegen ihre beiden Hauptlaufanschlüsse im fertigen SVG weniger als 48 Einheiten auseinander, wird stattdessen eine kompakte Bézier-Schleife verwendet. Beide Anschlusspositionen bleiben dabei exakt auf ihren Flusskilometern. Die Klassen `.branch-side-stream-short` und `.branch-side-stream-long` erlauben getrennte CSS-Anpassungen.

Haben Seitenarme keinen eigenen Namen oder tragen lediglich denselben Namen wie der Hauptfluss, erscheint kein zusätzliches Flusslabel. Mehrteilige Arme enthalten im River-JSON zusätzlich `way_ids`, `relation_id`, `path_node_ids` und `path_length_km`. Im Debug-Modus werden alle beteiligten Ways, eine erkannte Relation und beide Anschluss-Nodes einzeln verlinkt.

Komponenten mit mehr als zwei Hauptlaufkontakten werden bewusst nicht zu einem einzigen Seitenarm vereinfacht. Sie erscheinen derzeit unter `metadata.unresolved_side_stream_components` im River-JSON und benötigen später ein Modell für verzweigte beziehungsweise gleichwertige Hauptarme. Ebenso werden Zuflüsse, die in einen Seitenarm münden, noch nicht als eigenes untergeordnetes System gerendert.

### Wegpunkte und Ereignisse

Wehre, Furten und andere Punktereignisse werden als typisierte SVG-Symbole dargestellt. Die Art des Ereignisses steckt in CSS-Klassen wie `event-weir`, `event-ford`, `event-dam`, `event-mouth` oder `event-source`. Die Flusskilometermarke wird immer angezeigt; ein Textlabel erscheint nur, wenn das OSM-Objekt einen Eigennamen besitzt.

Quelle und Mündung werden als eigene Endpunktsymbole dargestellt. Im Tooltip heißen sie schlicht „Quelle“ bzw. „Mündung“. An der Mündung versucht das Modell zusätzlich, das aufnehmende Gewässer zu bestimmen. Ein lineares aufnehmendes Gewässer wird waagerecht durch den Mündungspunkt gezeichnet und sein Name unterhalb der `0.0 km`-Marke angezeigt. Soweit sich aus der OSM-Way-Richtung eine Fließrichtung bestimmen lässt, wird sie durch dieselbe Chevron-Textur dargestellt; daraus ergibt sich zugleich, ob der dargestellte Fluss orografisch links oder rechts einmündet.

Bei einem See, Teich, Stausee, einer sonstigen Gewässerfläche oder dem Meer wird stattdessen eine richtungslose Gewässerfläche dargestellt. Die Anschluss-Abfrage berücksichtigt dafür auch `natural=water`, `water=*`, Wasser-Multipolygone und `natural=coastline`, soweit sie über die am Hauptlauf berührten OSM-Ways erreichbar sind.

Alle sichtbaren Beschriftungen werden in einer einzigen Textzeile ausgegeben. Ereignis- und Astlabels werden auf jeder Seite der Hauptachse gemeinsam nach ihrer gewünschten Kilometerposition sortiert und bei Bedarf auf mindestens 18 SVG-Einheiten Abstand verteilt. Das zugehörige Symbol beziehungsweise der Gewässeranschluss bleibt an der metrisch korrekten Position; bei einer Verschiebung verbindet eine Führungslinie (`.label-leader`) Label und Anker.

Die Kollisionsvermeidung misst derzeit keine tatsächlichen Textbreiten und verschiebt keine Ereignissymbole. Mehrere nahezu punktgleiche Symbole können sich deshalb weiterhin überdecken, während ihre Labels lesbar bleiben.

Die frühere pauschale Beschriftung „Verzweigung“ allein aufgrund eines Graphgrades > 2 wurde entfernt, weil daraus keine verlässliche hydrologische Bedeutung folgt.

### CSS und SVG-Struktur

Die SVG-Ausgabe ist so strukturiert, dass Darstellungselemente möglichst gezielt über CSS und stabile IDs angepasst werden können. Beispiele:

- `#main-stem`, `.river`, `.main-stem`
- `#flow-main-stem`, `.flow-indicator`, `.flow-indicator-main-stem`
- `#branch-way-<OSM-ID>`, `.branch-object`, `.branch-tributary`, `.branch-distributary`, `.branch-side-stream`, `.branch-side-stream-short`, `.branch-side-stream-long`
- `#flow-branch-way-<OSM-ID>`, `.flow-indicator-tributary`, `.flow-indicator-distributary`
- `#event-node-<OSM-ID>`, `.event-object`, `.event-object-weir`, `.event-object-ford`; die eigentlichen Symbole tragen zusätzlich `.event-weir`, `.event-ford`, `.event-mouth`, `.event-source` usw.
- `#mouth-receiver-…`, `.mouth-receiver`, `.mouth-receiver-line`, `.receiver-area`, `.receiver-bank-left`, `.receiver-bank-right`
- `#flow-mouth-receiver`, `.flow-indicator-mouth-receiver`
- `#legend`, `.legend-text`, `.legend-title`
- `.debug`, `.debug-link`, `.debug-way-id`, `.debug-node-id`
- `.label-leader`, `.event-label-leader`, `.branch-label-leader`

Die Trennung zwischen Objektgruppen und Symbolklassen ist bewusst: CSS-Eigenschaften wie `stroke` und `stroke-width` der Symbole dürfen nicht auf Textbeschriftungen vererbt werden.

Die Legende wird nur mit `--legend` gerendert. Sie verwendet für ihre Symbole dieselben Ereignis- und Gewässerklassen wie der eigentliche Verlauf und führt die tatsächlich vorkommenden Objektarten einzeln auf.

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

Die Bestimmung von Mündung und Hauptlauf ist derzeit heuristisch. Mehrteilige Seitenarme mit genau zwei Hauptlaufkontakten werden unterstützt, soweit ihre Ways durch die begrenzte Nachbarschaftsabfrage oder eine Wasserweg-Relation im Datensatz enthalten sind. Komplexe Deltas, Komponenten mit mehr als zwei Hauptlaufkontakten, hierarchische Nebengewässersysteme und geometrische Kreuzungen ohne gemeinsamen OSM-Node sind weitere Ausbauschritte.

Für später ist außerdem Internationalisierung vorgesehen: Zahlenformat und Dezimaltrennzeichen sollen über eine Locale gesteuert werden können, und bei mehrsprachigen OSM-Namen soll eine gewünschte Sprachvariante (`name:de`, `name:en` usw.) auswählbar sein. Das ist derzeit noch nicht implementiert.
