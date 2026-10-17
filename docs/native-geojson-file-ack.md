# GeoJSON-Dateibestätigung statt doppelter Rückübertragung

Die Publikation gehaltener nativer Batch-Modelle verwendet für GeoJSON-Dateien
Schema 92 (`model_geojson_file`). Rust schreibt mit der bestehenden Feature-
Erzeugung und dem bisherigen Serializer auf den temporären Ausgabepfad. Die
Antwort enthält nur Schema, Flusskennung, Pfad und geschriebene Bytezahl; die
vollständige FeatureCollection muss nicht zusätzlich über die Worker-Pipe zurück.
Der In-Memory-Aufruf bleibt unverändert bei Schema 91 mit vollständiger Antwort.

Python prüft die Bestätigung vollständig und liest ausschließlich den erwarteten
temporären Pfad. Das konfigurierte Antwortlimit des Workers begrenzt auch die
akzeptierte Dateigröße. Der Lesezugriff endet spätestens ein Byte nach der
bestätigten Länge; abweichende Länge, fehlende Datei, ungültiges UTF-8/JSON oder
falsche Bestätigungsfelder sind Fehler. Danach prüft derselbe GeoJSON-Decoder
Hauptlaufidentität/-reihenfolge, Bounds, Koordinatenherkunft und Ausgabeformat.
Der Vergleichsmodus prüft zusätzlich Datenstruktur und Dateibytes gegen Python.
Die bereits begrenzt gelesenen Bytes werden für diesen Vergleich wiederverwendet.

Die Zieldatei wird weiterhin erst nach erfolgreicher Prüfung atomar ersetzt.
Fehler erhalten eine vorhandene Datei und räumen das Staging-Verzeichnis auf.
Eine zu große Datei führt zu einem Fehler; eine erfolgreich empfangene kleine
Bestätigung lässt die Session dabei benutzbar. Direkt über die Pipe übergroße
Antworten behalten das bestehende Abbruchverhalten. Der Aufruf übernimmt keine
Modellschlüssel, erzeugt keinen Haltezustand und ändert die Budgetbuchung nicht.
Schema und Modellidentität werden vor dem Schreiben geprüft; Schema 92 setzt
einen Ausgabepfad voraus.

OSM-Geometriedaten werden weiterhin übertragen. Das vollständige Modell für die
übrigen Ausgabeadapter und der im Worker gehaltene Graph bleiben erhalten.
Python-GeoJSON, freie Schema-47-/50-Aufrufe und der gehaltene In-Memory-Aufruf
mit Schema 91 bleiben bestehen. Ein neu gebauter Worker mit Schema 92 ist
für den nativen Batch-Dateiexport nötig; es gibt keinen stillen Fallback.

## Validierung

Die Tests vergleichen Schema 91 mit Schema 92 einschließlich tatsächlicher
Antwortframes und Dateibytes. Sie prüfen falsche Bestätigung, Flusskennung,
Pfad, Länge, fehlende oder beschädigte Datei, falsche Koordinaten und Reihenfolge,
das Payload-Limit, benutzbare Session nach Dateiablehnung sowie Besitz und
Staging-Cleanup. Alle bestehenden gehaltenen GeoJSON-Fälle und die breitere
Publikations-, QA- und Batch-Integration werden ebenfalls geprüft.

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
