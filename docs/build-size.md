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

## JSON ohne Neuberechnung verkleinern

Ab der nächsten Erzeugung schreibt der Build Katalog, Manifest, River-JSON und Gewässer-GeoJSON kompakt. Einen bereits vollständig erzeugten Build kannst du nach dem Update direkt umformatieren:

```sh
python3 scripts/compact-build-json.py dist-harz
python3 scripts/analyze-build-size.py dist-harz --gzip-startup
```

Das Skript arbeitet Datei für Datei mit begrenztem Arbeitsspeicher und ersetzt jede Datei atomar. Es entfernt ausschließlich JSON-Leerraum außerhalb von Zeichenketten; alle Werte, Koordinaten und Identitäten bleiben erhalten. Währenddessen weder den Build noch den Upload für denselben Ausgabeordner starten. Für Deutschland entsprechend `dist-germany` angeben. Die frei gewordenen Bytes auf dem Datenträger sind messbar; gzip-Übertragung kann deutlich weniger profitieren, weil gzip den Leerraum schon gut komprimiert.

Das Frontend lädt Gewässer-GeoJSON erst bei der Auswahl eines Gewässers. Zuvor löste jeder Kartenausschnitt Vorladeanfragen für alle sichtbaren Gewässer aus. Damit entfallen unerwartete Downloads und ein mit jeder Kartenbewegung wachsender Cache. Der Browser lädt den vollständigen Katalog nicht mehr; stattdessen nutzt er den schlanken Web-Index und Kacheln für den Kartenausschnitt.
