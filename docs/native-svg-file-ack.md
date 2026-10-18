# Native SVG-Datei prüfen und atomar veröffentlichen

Schema 95 des bestehenden `--river-svg-document`-Aufrufs berechnet den Plan
weiterhin einmal, schreibt das vollständige SVG auf einen temporären Pfad und
antwortet mit Plan, Flusskennung, Pfad und Bytezahl. Das vollständige SVG wird
nicht zusätzlich über die Worker-Pipe zurückübertragen. Direkte Schema-1- und
Schema-94-Aufrufe bleiben verfügbar; Schema 95 benötigt einen Ausgabepfad und
ist auf vollständige Dokumente beschränkt.

Python prüft weiterhin den vollständigen Plan. Die Bestätigung muss genau zum
angeforderten Fluss und temporären Pfad passen. Das bestehende Antwortlimit der
Session begrenzt auch die akzeptierte SVG-Dateigröße; direkte Binary-Aufrufe
verwenden dafür 512 MiB. Der Lesezugriff endet spätestens ein Byte nach der
bestätigten Länge. Länge, UTF-8, XML, Dokumentidentität, Optionen, Dimensionen,
Elemente, Koordinaten und Ebenenreihenfolge werden wie bisher geprüft.
Compare prüft zusätzlich Plan und vollständigen Dokumentinhalt gegen Python.

Erst nach allen Prüfungen wird die Zieldatei atomar ersetzt. Fehler erhalten
eine vorhandene Datei und räumen das Staging-Verzeichnis auf. Eine zu große
Datei führt zu einem Fehler, ohne eine erfolgreich antwortende Session zu
beenden. Direkt über die Pipe übergroße Antworten behalten ihr bestehendes
Abbruchverhalten. Es entstehen keine neuen Handles oder Budgetbuchungen.

Python-Rendering bleibt Standard und behält seine bisherige Schreibsemantik.
Modell, Optionen und Stylesheet sowie der vollständige Plan für die Validierung
werden weiterhin übertragen. Vollständig native Publikation bleibt offen.
Ein neu gebauter Worker mit Schema 95 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
