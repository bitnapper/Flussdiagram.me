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


### Reale Abnahme vom 17. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF, denselben Quellstand
und dasselbe Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads,
ein Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf verwendet für den Dateiaufruf Schema 91 mit vollständiger Antwort
und erstellt erst danach eine Bestätigung für denselben begrenzten Dateileser.
Die Messung erfasst die tatsächlichen Worker-Frames vor dieser Anpassung.
Publikationsansicht, gehaltene QA und Metadaten-Rollenplan sind gleich.

| Messgröße | Vollständige Antwort, Schema 91 | Dateibestätigung, Schema 92 |
| --- | ---: | ---: |
| GeoJSON-Anfrageframes | 60.897.734 Byte | 60.897.750 Byte |
| GeoJSON-Antwortframes | 6.576.204 Byte | 1.730 Byte |
| Anfrage und Antwort zusammen | 67.473.938 Byte | 60.899.480 Byte |
| CLI-Wallzeit | 102,997 s | 95,266 s |
| Summe Datenexport-Phasen, inkl. Modell-JSON | 4,252 s | 3,226 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,455 GiB | 4,456 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlichen Antwortframes inklusive Hülle und Zeilenende sinken um
**99,974 %**. Anfrage und Antwort zusammen sinken um
**6.574.458 Byte / 9,744 %**.
Jeder der acht Flüsse hat kleinere Antworten und insgesamt weniger GeoJSON-
Framebytes. Der OSM-Geometrieinhalt der Anfragen bleibt erhalten; kleine Längen-
unterschiede entstehen durch Operationsnamen und temporäre Ausgabepfade.
Die Bestätigung ersetzt keine Geometrieprüfung: Beide Modi verwenden denselben
begrenzt gelesenen und validierten Dateiinhalt. Gemessen wird GeoJSON, nicht der
gesamte IPC-Verkehr. Ein Messpaar ist kein allgemeiner Geschwindigkeits- oder
Skalierungsnachweis und kein historischer Binary-Vergleich.

Alle 608 öffentlichen Dateien stimmen zwischen den Läufen und mit dem vorherigen
GeoJSON-Nachweis bytegenau überein. Die Buildberichte sind nach Entfernung
lediglich von `slowest_phase` gleich. Beide Läufe veröffentlichen acht Flüsse ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff, übriggebliebene
Staging-Verzeichnisse oder Worker. Je ein Rust-Prozess, vier Modellthreadstarts
und höchstens zwei aktive Modellworker. RSS wird alle 50 ms abgetastet und kann
gemeinsame Speicherseiten mehrfach zählen. Die Abnahme gilt für acht Flüsse,
nicht für den gesamten Katalog oder Deutschland.

Validierung: **1.404 verschiedene Python-Prüffälle** (744 gezielt, 660 weitere),
**63 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der maschinenlesbare
[Nachweis](migration-proofs/niedersachsen-native-geojson-file-ack-20261017.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen beider
Richtungen je Fluss, Artefakthashes, vollständige Buildmetriken und Messgrenzen.
