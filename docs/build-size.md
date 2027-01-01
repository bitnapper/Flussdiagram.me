# Größe eines Regional-Builds messen

```sh
make size OUTPUT=dist-dach
```

`Logisch` zählt jeden Pfad. `Einmalig` zählt Dateien mit mehreren Hardlinks
nur einmal und ordnet sie bevorzugt `site/` zu. `Belegt` zeigt die tatsächlich
belegten Dateiblöcke. Das erklärt, warum das Entfernen einer Arbeitskopie
mit Hardlink zur Website kaum Platz freigibt.

Der Browser lädt zunächst `web-index.json`, danach die sichtbaren Katalogkacheln
und bei Auswahl die Gewässerdetails. Der Standardbuild komprimiert Kacheln und
Gewässerdetails bereits mit gzip. Die Vollindizes `manifest.json` und
`catalogue.geojson` stehen lokal für Werkzeuge zur Verfügung. Die Zeile
`Website – Vollindizes` zählt zum lokalen Speicherbedarf. Beim Upload
werden diese beiden Dateien ausgelassen.

Für eine zusätzliche Messung der möglichen gzip-Übertragungsgröße des Startindex
verwende `python3 scripts/analyze-build-size.py dist-dach --gzip-startup`.
Mit `--json` lässt sich das Ergebnis maschinell auswerten.

## Upload-Bestand

`make size` zeigt für `site/` auch die Anzahl und die logische Größe der
Gewässerdetails, HTML-Seiten, Katalogkacheln und sonstigen Webressourcen.
Als `OUTPUT` funktioniert auch der Webordner selbst mit `web-index.json`.
Die Messung läuft lokal im selben Durchgang wie die Speicheranalyse.

`Upload gesamt` zählt jeden regulären Dateipfad, da rsync die Hardlinks des
Builds beim Upload als getrennte Dateien behandelt. `Vom Upload ausgeschlossen`
zählt nur herausgefilterte Dateien innerhalb der Website. Arbeitsdaten außerhalb
der Website, symbolische Links und Sonderdateien gehen in keine der beiden Summen ein.
Die Menge der Änderungen seit dem letzten Upload hängt vom Serverstand ab.
Mit `make upload ARGS="--dry-run"` lässt sich der Abgleich vorab prüfen.

`make size ARGS="--json"` liefert unter `upload` die Gruppen `details`, `html`,
`tiles`, `other`, `total` und `excluded` mit jeweils `files` und `bytes`.
Analyse und Upload verwenden [dieselbe Ausschlussliste](../scripts/upload-excludes.txt).
Ein führender Schrägstrich verankert den Pfad im Webordner. Einzelne Dateinamen
ohne Schrägstrich gelten auf jeder Ebene. Verwende nur wörtliche Namen ohne Platzhalter.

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
