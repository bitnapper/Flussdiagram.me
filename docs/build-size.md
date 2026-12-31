# Größe eines Regional-Builds messen

Nach einem abgeschlossenen Build vom Repository aus:

```sh
python3 scripts/analyze-build-size.py dist-harz --gzip-startup
```

Das Skript zählt alle Dateien im Ausgabeordner und gruppiert die Gewässerartefakte nach GeoJSON, River-JSON, Web-SVG, optionalem eigenständigem SVG und alten `-embedded.svg`-Dateien. Es zeigt die zehn größten Gewässer-GeoJSON-Dateien und die tatsächliche Startdatei `web-index.json`, die vollständigen Indizes sowie die größten Katalogkacheln getrennt an. Mit `--gzip-startup` wird die mögliche gzip-Übertragungsgröße der Startdatei tatsächlich gemessen; das erzeugt keine weiteren Dateien. Für Auswertungen lässt sich `--json` ergänzen.

Die Gesamtgröße auf dem Datenträger ist **nicht** die Startmenge im Browser: Nach #252 lädt die Website zunächst `web-index.json`, danach sichtbare Katalogkacheln und bei Auswahl die einzelnen Gewässerdateien. `manifest.json` und `catalogue.geojson` bleiben für Werkzeuge erhalten. Die gzip-Größe ist ebenfalls nur ein Vergleichswert. Ob die Website komprimiert ausliefert, im Browser-Netzwerkpanel anhand von `Content-Encoding` und `Transferred` prüfen. Einen harten Reload bei geöffnetem Netzwerkpanel ausführen und zusätzlich die Zeit bis zur fertigen Übersicht sowie den Speicherverbrauch des Tabs beachten.

Wichtige nächste Entscheidungen anhand der Messung:

- Hoher GeoJSON-Anteil: Kompakte Serialisierung und vereinfachte Objektgeometrien mit Erhalt der Karten- und Highlight-Funktionen prüfen.
- Große Startdateien: Größe des kompakten Web-Index messen; Katalogkacheln sind bereits umgesetzt. Die vollständigen Indizes werden vom Browser nicht geladen.
- Viele gleichzeitig geladene Einzeldateien: Vorladen sichtbarer Gewässer begrenzen und den Cache im Browser beschränken.
- Relevanter SVG-Anteil: Eigenständige Exporte nur mit `--standalone-svg` erzeugen.

## Inhalte der Gewässerdateien messen

```sh
make size OUTPUT=dist-browser ARGS="--details"
make size OUTPUT=dist-browser ARGS="--details --json"
```

Ohne `--details` liest die Größenmessung nur Dateiinformationen. Die Option
ergänzt die Auswertung um die veröffentlichten Fluss- und Gewässermodelle.
Sie berücksichtigt eingebettetes GeoJSON und die separaten Geometriedateien
älterer Builds. Arbeitskopien, Katalogkacheln, Vollindizes und Berichte bleiben
aus dieser Detailtabelle heraus. Das Skript verarbeitet die Inhalte Datei für
Datei und schreibt keine Änderungen. Im Terminal meldet es den Fortschritt
alle 10.000 Gewässerdateien auf der Standardfehlerausgabe.

Die Tabelle basiert auf kompakt serialisiertem UTF-8-JSON. Leerraum, Escapes
und die Schreibweise von Zahlen können von der Originaldatei abweichen.
Jedes Byte zählt nur in einer Zeile. Beispielsweise sind Tags aus den
OSM-Objekten und Koordinaten aus dem übrigen GeoJSON herausgerechnet.

Unter `details` enthält die JSON-Ausgabe die entpackte Größe (`raw_bytes`), die
kompakte Vergleichsgröße (`compact_bytes`) und die Aufteilung (`parts_bytes`).
`repeated_value_bytes` zählt ab dem zweiten Vorkommen pro Datei die Werte
identischer nicht leerer Tag-Objekte und kompletter Koordinatenlisten in
gleicher Reihenfolge. Das ist eine Obergrenze für die Einsparung durch
Wiederverwendung dieser Werte, da Verweise ebenfalls Platz benötigen.
`stored_bytes` summiert die gespeicherten Dateigrößen der Gewässerdetails.
`compressed_files` zählt die bereits als gzip vorliegenden Dateien. Für
`gzip_bytes` zählen diese mit ihrer tatsächlichen Größe. Nur unkomprimierte
Dateien werden probeweise mit gzip auf Stufe 6 komprimiert.
Dieser Vergleich ist unabhängig von der
Wiederholungsanalyse. Die Einsparungen lassen sich nicht addieren.

## JSON ohne Neuberechnung verkleinern

Ab der nächsten Erzeugung schreibt der Build Katalog, Manifest, River-JSON und Gewässer-GeoJSON kompakt. Einen bereits vollständig erzeugten Build kannst du nach dem Update direkt umformatieren:

```sh
python3 scripts/compact-build-json.py dist-harz
python3 scripts/analyze-build-size.py dist-harz --gzip-startup
```

Das Skript arbeitet Datei für Datei mit begrenztem Arbeitsspeicher und ersetzt jede Datei atomar. Es entfernt ausschließlich JSON-Leerraum außerhalb von Zeichenketten; alle Werte, Koordinaten und Identitäten bleiben erhalten. Währenddessen weder den Build noch den Upload für denselben Ausgabeordner starten. Für Deutschland entsprechend `dist-germany` angeben. Die frei gewordenen Bytes auf dem Datenträger sind messbar; gzip-Übertragung kann deutlich weniger profitieren, weil gzip den Leerraum schon gut komprimiert.

Das Frontend lädt Gewässer-GeoJSON erst bei der Auswahl eines Gewässers. Zuvor löste jeder Kartenausschnitt Vorladeanfragen für alle sichtbaren Gewässer aus. Damit entfallen unerwartete Downloads und ein mit jeder Kartenbewegung wachsender Cache. Der Browser lädt den vollständigen Katalog nicht mehr; stattdessen nutzt er den schlanken Web-Index und Kacheln für den Kartenausschnitt.
