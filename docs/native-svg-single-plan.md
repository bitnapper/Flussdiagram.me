# Renderplan und vollständiges SVG gemeinsam erzeugen

Schema 94 des bestehenden `--river-svg-document`-Aufrufs liefert den nativen
Renderplan und das daraus erzeugte vollständige SVG gemeinsam. Der produktive
Rust- und Compare-Pfad benötigt dadurch nur einen Planaufbau und einen
Worker-Aufruf pro Dokument. Das Modell, Layout und die Optionen werden nur
einmal paketiert und übertragen.

Python verwendet für den zurückgegebenen Plan denselben strikten Validator und
denselben Decoder wie für eigenständige Renderpläne. Die vollständige SVG wird
anschließend wie bisher gegen Modellidentität, Optionen, Dimensionen, XML,
Elemente, Koordinaten und Ebenenreihenfolge geprüft. Compare prüft weiterhin den
nativen Plan gegen Python und das vollständige SVG bytegenau gegen Python.
Fehler vor dem Schreiben erhalten vorhandene Dateien. Diese Änderung führt
keine neue atomare SVG-Veröffentlichung ein.

Eigenständige Renderplanaufrufe bleiben verfügbar, einschließlich nativer
Interpolation zusätzlicher y-Abfragen. Schema 1 des Dokumentschreibers mit
`document`, `branches` und `terminals` bleibt direkt verwendbar. Schema 94 ist
auf vollständige Dokumente beschränkt. Stylesheet-Dateien und Optionen liest
weiterhin Python; das Modell wird für diesen Aufruf weiterhin übertragen.

Ein neu gebauter Worker mit Schema 94 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads, ein
Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf verwendet den eigenständigen Plan und den Schema-1-Dokumentschreiber;
der optimierte Lauf verwendet Schema 94. Beide validieren Plan und Dokument.
GeoJSON-Auswahl, Metadaten-Rollenplan und gehaltene QA sind in beiden Läufen gleich.

| Messgröße | Getrennte Plan- und Dokumentaufrufe | Gemeinsamer Aufruf |
| --- | ---: | ---: |
| SVG-Worker-Aufrufe für acht Dokumente | 16 | 8 |
| Anfrageframes | 2.988.784 Byte | 1.518.112 Byte |
| Antwortframes einschließlich Plan und SVG | 5.969.666 Byte | 5.969.202 Byte |
| Beide Richtungen zusammen | 8.958.450 Byte | 7.487.314 Byte |
| CLI-Wallzeit | 93,233 s | 90,137 s |
| Summe SVG-Phasen | 1,992 s | 0,694 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,065 GiB | 4,177 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Anfrageframes sinken um **49,206 %**. Der gesamte
gemessene SVG-Verkehr sinkt um **1.471.136 Byte /
16,422 %**. Alle acht Flüsse übertragen insgesamt weniger
Bytes. Gemessen sind tatsächliche Frames einschließlich Hülle und Zeilenende,
mit Plan- und Dokumentantworten in beiden Modi. Dies ist SVG-Verkehr,
nicht der gesamte IPC-Verkehr. Ein Messpaar belegt keine allgemeine
Beschleunigung oder Skalierung; es ist kein historischer Binary-Vergleich.

Alle **608 öffentlichen Dateien** stimmen zwischen beiden Läufen sowie mit dem
vorherigen Schema-93-Nachweis bytegenau überein. Die Buildberichte sind nach
Entfernung lediglich von `slowest_phase` gleich. Acht Flüsse werden ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging
veröffentlicht. Beide Läufe verwenden je einen Rust-Prozess, vier
Modellthreadstarts und höchstens zwei aktive Modellworker; danach bleiben keine
Worker übrig. Der RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten
mehrfach zählen. Die Abnahme umfasst acht Flüsse, nicht den gesamten Katalog
oder Deutschland.

Validierung: **4.284 verschiedene Python-Prüffälle** (428 gezielt, 3.856 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die bisherigen Fehlerprüfungen manipulieren den Plan in der gemeinsamen
Dokumentantwort; eigenständige Pläne verwenden weiterhin denselben Validator. Neue Tests
prüfen einen einzelnen Worker-Aufruf ohne weitere Planaufrufe und bytegleiche
Dokumente für alle drei Layouts und beide Skalierungen. Die komplette Python-
Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-svg-single-plan-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen beider
Richtungen je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.
