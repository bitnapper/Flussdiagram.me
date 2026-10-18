# GeoJSON-Geometrie auf benötigte Objekte begrenzen

Schema 93 (`model_geojson_roots`) bestimmt aus dem gehaltenen Batch-Modell die
für GeoJSON benötigten Knoten-, Way- und Relationskennungen. Der Aufruf nutzt
dieselbe Modellprojektion wie Schema 91/92, einschließlich einer Ebene von
Nebenarmen. Er erzeugt keine neuen Handles und verändert Besitz und Budget nicht.

Python ergänzt die erreichbaren Relations-Ways und deren Knoten. Relationszyklen,
unterschiedliche Dictionary-Schlüssel und OSM-Kennungen sowie gleiche
OSM-Kennungen mehrerer Relationsobjekte folgen der nativen Traversierung.
Fehlende Objekte bleiben fehlend. Alle Relationszeilen und ihre Reihenfolge
bleiben erhalten: Auch unbenutzte Relationen können zur öffentlichen
Hauptlaufidentität beitragen. Unbenutzte Knoten und Ways werden nicht übertragen;
ihre grundlegenden Koordinaten-, Kennungs- und Tagprüfungen bleiben erhalten.

Der gehaltene In-Memory- und Dateiexport verwendet die kleinere Auswahl.
Feature-Erzeugung, Koordinatenprüfung am ursprünglichen Datensatz, begrenztes
Dateilesen, Vergleichsmodus und atomare Veröffentlichung bleiben bestehen.
Freie Schema-47-/50-Aufrufe behalten ihre vollständigen Anfragen. Ein neu gebauter
Worker mit Schema 93 ist für gehaltene GeoJSON-Exporte erforderlich:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

Der zusätzliche Planaufruf hat eigene Anfrage- und Antwortkosten. Messungen
müssen beide Aufrufe und beide Übertragungsrichtungen berücksichtigen.
Vollständig native Publikation sowie die übrigen OSM-Adapter bleiben offen.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads, ein
Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf überspringt ausschließlich den Planaufruf und überträgt alle
Knoten und Ways; beide Läufe verwenden Schema 92 und dieselbe Dateiprüfung.

| Messgröße | Vollständige Geometrie | Schema-93-Auswahl |
| --- | ---: | ---: |
| GeoJSON-Aufrufe einschließlich Plan | 8 | 16 |
| Anfrageframes einschließlich Plan | 60.897.814 Byte | 6.933.166 Byte |
| Antwortframes einschließlich Plan | 1.794 Byte | 234.416 Byte |
| Beide Richtungen zusammen | 60.899.608 Byte | 7.167.582 Byte |
| CLI-Wallzeit | 91,989 s | 92,023 s |
| Summe Datenexport-Phasen, inkl. Modell-JSON | 3,107 s | 1,693 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,457 GiB | 4,120 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Anfrageframes sinken um **88,615 %**. Mit den zusätzlichen
Planantworten sinkt der gesamte gemessene GeoJSON-Verkehr um
**53.732.026 Byte / 88,230 %**.
Alle acht Flüsse übertragen insgesamt weniger Bytes. Gemessen sind tatsächliche
Frames einschließlich Hülle und Zeilenende, mit allen acht Planaufrufen und
allen acht Dateiaufrufen im optimierten Lauf. Dies ist GeoJSON-Verkehr,
nicht der gesamte IPC-Verkehr. Die größeren Antworten durch die Objektpläne
sind in der Gesamtbilanz enthalten. Ein Messpaar belegt keine allgemeine
Beschleunigung oder Skalierung; es ist kein historischer Binary-Vergleich.

Alle **608 öffentlichen Dateien** stimmen zwischen beiden Läufen sowie mit dem
vorherigen Schema-92-Nachweis bytegenau überein. Die Buildberichte sind nach
Entfernung lediglich von `slowest_phase` gleich. Acht Flüsse werden ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging
veröffentlicht. Beide Läufe verwenden je einen Rust-Prozess, vier
Modellthreadstarts und höchstens zwei aktive Modellworker; danach bleiben keine
Worker übrig. Der RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten
mehrfach zählen. Die Abnahme umfasst acht Flüsse, nicht den gesamten Katalog
oder Deutschland. Der gehaltene Graph und die logische Budgetbuchung bleiben
unverändert.

Validierung: **1.424 verschiedene Python-Prüffälle** (764 gezielt, 660 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-geojson-geometry-subset-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen beider
Richtungen je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.
