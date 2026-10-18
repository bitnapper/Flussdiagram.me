# SVG-Dateien direkt aus gehaltenen Batch-Modellen

Schema 96 (`model_svg_file`) verwendet das fertige native Modell aus dem
gehaltenen Batch-Ergebnis. Der vollständige Modellinhalt wird für diese
SVG-Anfrage nicht erneut übertragen. Python bestimmt die Abfragekilometer und
liefert Layout, Optionen, Stylesheet, Objektidentitätstoken und temporären
Ausgabepfad.

Rust stellt dieselbe Renderdarstellung her wie der freie SVG-Adapter:
Q-/R-/W-Identitäten, dezimale OSM-Kennungen, Hauptlauf-Untergrundabschnitte und
die Ausblendung von Altwasser-Passagen sowie entsprechenden Quell-/Mündungsflächen.
Ganzzahlige Kennungen werden verlustfrei in Dezimaltext umgewandelt; bereits
als Dezimaltext gespeicherte große Kennungen bleiben erhalten. Gleitkomma-
und boolesche Kennungen werden vor dem Schreiben abgelehnt.
Die Token bewahren mehrfach referenzierte Ereignis- und Passageobjekte unabhängig
von deren OSM-Kennung. Ihre Anzahl und kanonische Referenzform werden geprüft.
Der Aufruf prüft Modellbesitz und Flusskennung über dieselbe Publikationsgrenze
wie QA, Metadaten und GeoJSON und verändert weder Handles noch Budget.

Planer, vollständiger Dokumentschreiber, begrenzter SVG-Dateileser und atomare
Veröffentlichung werden gemeinsam mit Schema 95 verwendet. Python validiert
weiterhin den Plan und das vollständige Dokument; Compare prüft beides gegen
Python. Fehler erhalten vorhandene Dateien und räumen das Staging auf. Ein
Dateilimitfehler lässt eine erfolgreich antwortende Session benutzbar.

Der native Website-Batch verwendet Schema 96 automatisch. Direkte Schema-1-,
94- und 95-Aufrufe sowie eigenständige Renderpläne bleiben verfügbar. Ein
gehaltenes Modell benötigt seine vom Aufrufer besessene Worker-Session; es gibt
keinen stillen Fallback. Das Modell für andere Python-Ausgabeadapter wird
weiterhin gelesen. Der vollständige Graph bleibt bis zum Drop im Worker;
logische Budgetbuchung und vollständig native Publikation bleiben eigene Themen.
Layout, Stylesheet, Kilometerabfragen und die vollständige Planantwort werden
weiterhin übertragen. Ein neu gebauter Worker mit Schema 96 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads, ein
Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf überträgt das Python-Modell mit Schema 95, indem ausschließlich
der gehaltene Modellschlüssel für SVG ungenutzt bleibt. Der gehaltene Lauf
verwendet Schema 96. Beide verwenden denselben Planer, vollständigen
Dokumentschreiber, begrenzten Dateileser und die atomare Veröffentlichung.
Dies ist kein historischer Binary-Vergleich.

| Messgröße | Freies Modell, Schema 95 | Gehaltenes Modell, Schema 96 |
| --- | ---: | ---: |
| SVG-Aufrufe | 8 | 8 |
| Anfrageframes | 1.519.012 Byte | 106.854 Byte |
| Antwortframes einschließlich Plan | 3.052.732 Byte | 3.052.516 Byte |
| Beide Richtungen zusammen | 4.571.744 Byte | 3.159.370 Byte |
| CLI-Wallzeit | 95,033 s | 89,402 s |
| Summe SVG-Phasen | 0,663 s | 0,602 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,177 GiB | 4,176 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Anfrageframes sinken um **92,966 %**. Der gesamte
gemessene SVG-Verkehr sinkt um **1.412.374 Byte /
30,894 %**. Alle acht Flüsse übertragen insgesamt weniger
Bytes. Enthalten sind Hülle, Zeilenende, Layout, Stylesheet, Optionen,
Abfragekilometer, Identitätstoken, vollständige Planantworten und Bestätigungen.
Gemessen wird SVG, nicht der gesamte IPC-Verkehr. Ein Messpaar belegt keine
allgemeine Beschleunigung oder Skalierung.

Alle **608 öffentlichen Dateien** stimmen zwischen beiden Läufen und mit dem
vorherigen Schema-95-Nachweis bytegenau überein. Die Buildberichte sind nach
Entfernung lediglich von `slowest_phase` gleich. Acht Flüsse werden ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging
veröffentlicht. Beide Läufe verwenden je einen Rust-Prozess, vier
Modellthreadstarts und höchstens zwei aktive Modellworker; danach bleiben keine
Worker übrig. Der RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten
mehrfach zählen. Die Abnahme umfasst acht Flüsse mit den standardmäßigen primären SVG-Dateien,
nicht den gesamten Katalog oder Deutschland. Optionale zusätzliche regionale
Standalone-SVGs verwenden weiterhin den freien Schema-95-Pfad. Der gehaltene Graph und seine Budgetbuchung bleiben erhalten.

Validierung: **4.397 verschiedene Python-Prüffälle**
(541 gezielt, 3.856 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Neue Fälle vergleichen freien, gehaltenen und Python-Export für
alle Layouts und Skalierungen, Altwasser, Aliasobjekte, Q-/R-/W-Kennungen und
reale native Batch-Modelle. Sie prüfen außerdem Token-/Schemafehler, fremde
Handles, Grenzen numerischer Kennungen, unveränderte Budgets, Dateilimit,
benutzbare Session sowie erhaltene Zieldateien und Staging-Cleanup.
Die komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-retained-svg-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, Framegrößen beider Richtungen
je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.

Die spätere Ergänzung [native-retained-standalone-svg.md](native-retained-standalone-svg.md)
bindet auch die optionalen zusätzlichen regionalen Standalone-SVGs an denselben
gehaltenen Schlüssel an. Die oben dokumentierte Abnahme dieser Stufe umfasst
weiterhin die primären SVGs.
