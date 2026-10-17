# QA mit gehaltenem Batch-Modell

Die Publikation nativer Website-Batches nutzt für native Modell-QA automatisch
Schema 88 (`model_qa`), auch beim API-Vergleichsmodus `qa_backend="compare"`. Der Aufruf enthält den
caller-eigenen Ergebnisschlüssel, die Flusskennung und die genaue OSM-Auswahl des
Python-Publikationsadapters. Modell, Hauptlauf-Way-IDs und Hauptlaufkanten werden
im Worker aus demselben gehaltenen `{graph, model}`-Ergebnis gelesen. Sie müssen
für QA nicht erneut aus Python serialisiert und zum Worker übertragen werden.
Die bisherigen Schema-46-QA-Regeln und der Befunddecoder bleiben gemeinsam genutzt.

Schema 88 ist ein lesender Aufruf: kein neuer Halteschlüssel, keine Übernahme oder
Freigabe des Ergebnisses und keine Änderung seiner Budgetbuchung. Flusskennung,
Schema, Ergebnishülle und Graph-Grundstruktur werden vor QA geprüft. R-/W-Modelle
verwenden die öffentliche `river_id`, wenn `wikidata_id` null ist. Die native
Projektion übernimmt nur die QA-relevanten Modellfelder. Diagnosedetails werden
weiter gegen die Python-Modellmetadaten geprüft und in deren ursprünglicher
Feldreihenfolge wiederhergestellt. `compare` prüft zusätzlich die komplette
Befundliste gegen die Python-Regeln.

Die OSM-Auswahl wird bewusst weiterhin übertragen: Der vom Ausgabeadapter
verwendete Datensatz ist der QA-Vertrag. Er darf nicht still durch eine andere
regionale Teilmenge ersetzt werden. Metadaten-Ergänzungen der Publikation ändern
die drei im gehaltenen Modell enthaltenen QA-Diagnosesammlungen nicht. Wer das
Modell nach der Übernahme fachlich verändert, muss den bisherigen freien
QA-Aufruf verwenden; die gehaltene Variante prüft das ursprüngliche Batch-Modell.

Python-QA, freie Modell-QA, Nicht-Batch-Modelle und ihre Standards bleiben erhalten.
Der aktivierte native Batch benötigt ein neu gebautes Rust-Binary mit Schema 88;
bei einem alten Worker gibt es keinen stillen Fallback oder Retry. Schema 87
überträgt weiterhin das vollständige Modell sowie kompakte Topologiefakten für
bestehende Ausgabeadapter. Der vollständige Graph bleibt bis zum regulären Drop
im Worker; dieser Schritt senkt deshalb dessen Haltebudget nicht.

## Validierung

Die Tests in `tests/test_retained_model_qa.py` vergleichen sämtliche synthetischen
QA-Regelfälle, eingefrorene Referenzmodelle aus seriellen und parallelen Batches,
Besitz/Budget bei Protokollfehlern, Pipeline-Routing, tatsächliche Anfrageframes,
eine geänderte OSM-Publikationsauswahl und die Erkennung eines nachträglich
veränderten Modells im Vergleichsmodus. Die bestehende Publikations-, Batch- und
QA-Integration wird zusätzlich geprüft.

### Reale Abnahme vom 17. Oktober 2026

Zwei frische Website-Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme,
Innerste und Leine verwenden dieselbe gepinnte Niedersachsen-PBF, denselben
Quellstand und dasselbe Release-Binary. Jeweils vier Flüsse pro Batch, zwei native
Modellthreads, ein Python-Buildjob, keine nebenläufigen Builds oder Tests. Der
kontrollierte Referenzlauf entfernt nur den gehaltenen Modellschlüssel aus dem
QA-Aufruf und verwendet dadurch den bisherigen Schema-46-Aufruf. Beide Läufe
verwenden bereits die kompakte Schema-87-Publikationsansicht.

| Messgröße | Bisheriger QA-Aufruf | Gehaltenes Modell |
| --- | ---: | ---: |
| QA-Anfrageframes, acht Flüsse | 26.508.692 Byte | 25.722.677 Byte |
| CLI-Wallzeit | 97,993 s | 101,671 s |
| Summe QA-Phasen | 0,733 s | 0,716 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,455 GiB | 4,458 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlich geschriebenen QA-Anfrageframes inklusive Hülle und Zeilenende
sinken zusammen um **786.015 Byte / 2,965 %**; jeder der acht Einzelaufrufe wird
kleiner. Die OSM-Auswahl dominiert weiterhin diese Anfragen. Die Zahlen betreffen
nur Modell-QA und sind keine Messung des gesamten IPC-Verkehrs. Ein einzelnes
Messpaar zeigt keinen allgemeinen Geschwindigkeits- oder Skalierungsgewinn.

Alle 608 öffentlichen Dateien stimmen zwischen beiden Läufen und mit dem
vorherigen Publikationsnachweis bytegenau überein. Die Buildberichte sind nach
Entfernung ausschließlich von `slowest_phase` gleich. Beide Läufe veröffentlichen
acht Flüsse ohne Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder
übriggebliebene Staging-Verzeichnisse/Worker. Pro Lauf ein Rust-Prozess, vier
Modellthreadstarts und maximal zwei aktive Modellworker. RSS wird alle 50 ms
abgetastet und kann gemeinsame Speicherseiten mehrfach zählen. Die Abnahme gilt
für diese acht Flüsse, nicht für den gesamten Katalog oder Deutschland.

Validierung: **1.099 verschiedene Python-Prüffälle** (439 gezielt, 660 weitere),
**62 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der maschinenlesbare
[Nachweis](migration-proofs/niedersachsen-native-retained-model-qa-20261017.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen je Fluss,
Artefakthashes und vollständige Buildmetriken.

Rust-Build aus dem Repository-Verzeichnis:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
