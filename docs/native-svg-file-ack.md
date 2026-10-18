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

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads, ein
Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf verwendet Schema 94 und schreibt dessen validierte SVG-Antwort
in denselben Staging-/Veröffentlichungspfad. Der Dateilauf verwendet Schema 95
mit begrenztem Dateileser. Beide prüfen den einmalig berechneten Plan und das
vollständige Dokument. Dies ist kein historischer Binary-Vergleich.

| Messgröße | SVG-Antwort, Schema 94 | Dateibestätigung, Schema 95 |
| --- | ---: | ---: |
| Dokumentaufrufe | 8 | 8 |
| Anfrageframes | 1.518.112 Byte | 1.519.012 Byte |
| Antwortframes einschließlich Plan | 5.969.202 Byte | 3.052.732 Byte |
| Beide Richtungen zusammen | 7.487.314 Byte | 4.571.744 Byte |
| CLI-Wallzeit | 93,588 s | 92,233 s |
| Summe SVG-Phasen | 0,723 s | 0,695 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,120 GiB | 4,177 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlichen Antwortframes sinken um **48,859 %**.
Der gesamte gemessene SVG-Verkehr sinkt um **2.915.570 Byte /
38,940 %**. Alle acht Flüsse übertragen insgesamt weniger
Bytes. Enthalten sind Hülle, Zeilenende, vollständige Planantworten und
Dateibestätigungen. Gemessen wird SVG, nicht der gesamte IPC-Verkehr.
Ein Messpaar belegt keine allgemeine Beschleunigung oder Skalierung.

Alle **608 öffentlichen Dateien** stimmen zwischen beiden Läufen und mit dem
vorherigen Schema-94-Nachweis bytegenau überein. Die Buildberichte sind nach
Entfernung lediglich von `slowest_phase` gleich. Acht Flüsse werden ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging
veröffentlicht. Beide Läufe verwenden je einen Rust-Prozess, vier
Modellthreadstarts und höchstens zwei aktive Modellworker; danach bleiben keine
Worker übrig. Der RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten
mehrfach zählen. Die Abnahme umfasst acht Flüsse, nicht den gesamten Katalog
oder Deutschland. Der gehaltene Graph und seine Budgetbuchung bleiben erhalten.

Validierung: **4.315 verschiedene Python-Prüffälle**
(459 gezielt, 3.856 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die neuen Fälle prüfen falsche Bestätigung, Identität, Pfad und Länge,
fehlende Datei, fehlerhaftes UTF-8/XML, Dateilimit mit weiter benutzbarer Session,
Schema-/Pfadpflicht sowie Inhalt und Größe beider Antwortmodi. Bestehende
Dokument- und Planfehler erhalten die Zieldatei; Staging wird aufgeräumt.
Die komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-svg-file-ack-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, Framegrößen beider Richtungen
je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.
