# OSM-Metadaten mit gehaltenem Batch-Modell

Schema 89 (`model_metadata`) bleibt als direkter Aufruf für die Auswahl
öffentlicher OSM-Objekte und ihrer Rollen verfügbar. Die aktuelle native
Publikation verwendet inzwischen den [Rollenplan mit Schema 90](native-metadata-role-plan.md),
der die vollständigen Verfügbarkeitslisten aus dieser Anfrage entfernt.
Der Aufruf enthält den caller-eigenen Ergebnisschlüssel, die Flusskennung und
nur noch die verfügbaren OSM-IDs und Relationseigenschaften des Ausgabeadapters.
Modellreferenzen und Hauptlauf-Way-IDs werden direkt aus dem gehaltenen
`{graph, model}`-Ergebnis gelesen. Die bestehenden Schema-43-Auswahlregeln und
der Python-Antwortdecoder werden gemeinsam verwendet.

Die Objektauswahl stammt weiterhin exakt aus dem Python-Publikationsdatensatz.
Tags einschließlich opaker Werte und ihrer ursprünglichen Schlüsselreihenfolge
werden dort unverändert ergänzt. Weder Tags noch die übrigen OSM-Objektattribute
müssen für diese Rollenauswahl nach Rust übertragen werden. Der Aufruf übernimmt
keinen Besitz, erzeugt keinen Halteschlüssel und verändert die Budgetbuchung
nicht. Identität, Schema und Ergebnishülle werden vor der Auswahl geprüft;
R-/W-Kennungen verwenden bei null `wikidata_id` die öffentliche `river_id`.

Der API-Vergleichsmodus `metadata_backend="compare"` prüft bei gehaltenen nativen
Modellen über Schema 90 weiterhin die
gesamte Liste gegen Python. Python-Metadaten, freie Modelle und Standards bleiben
erhalten. Bei einem nachträglich fachlich veränderten Python-Modell muss der
freie Aufruf verwendet werden: die gehaltene Variante verwendet das ursprüngliche
Batch-Modell. Alte Worker ohne Schema 89 liefern einen Fehler, keinen stillen
Fallback oder Retry.

Schema 87 überträgt für die Ausgabe weiter das vollständige Modell und kompakte
Topologiefakten. Der vollständige Graph bleibt bis zum regulären Drop im Worker.
Die OSM-Adapter und der logische Haltebedarf werden durch diesen Schritt nicht
ersetzt oder reduziert.

## Validierung

`tests/test_retained_model_metadata.py` prüft Objektrollen, fehlende Objekte,
Relationseigenschaften, opake Tags und deren Reihenfolge, R-/W-Identitäten,
Referenzmodelle aus seriellen und parallelen Batches, Besitzer/Budget bei Fehlern,
Pipeline-Ausgaben, tatsächliche Anfrageframes, geänderte Modelle und den gemeinsam
genutzten Antwortdecoder.

Ein neuer Rust-Build ist erforderlich:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```


### Reale Abnahme vom 17. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF, denselben Quellstand
und dasselbe Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads,
ein Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf entfernt nur den gehaltenen Modellschlüssel beim Metadatenaufruf
und verwendet damit die bisherige Schema-43-Anfrage. Kompakte Publikationsansicht
und gehaltene Modell-QA bleiben in beiden Läufen gleich.

| Messgröße | Bisheriger Aufruf | Gehaltenes Modell |
| --- | ---: | ---: |
| Metadaten-Anfrageframes, acht Flüsse | 10.622.559 Byte | 10.425.237 Byte |
| CLI-Wallzeit | 103,555 s | 102,637 s |
| Summe Metadaten-Phasen | 0,257 s | 0,307 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,455 GiB | 4,457 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlich geschriebenen Anfrageframes inklusive Hülle und Zeilenende
sinken zusammen um **197.322 Byte / 1,858 %**;
jeder Einzelaufruf wird kleiner. Gemessen wird nur die Metadaten-Rollenauswahl,
nicht der gesamte IPC-Verkehr. Ein einzelnes Messpaar belegt keinen allgemeinen
Geschwindigkeits- oder Skalierungsgewinn.

Alle 608 öffentlichen Dateien stimmen zwischen den Läufen und mit dem vorherigen
QA-Nachweis bytegenau überein. Die Buildberichte sind nach Entfernung ausschließlich
von `slowest_phase` gleich. Beide Läufe veröffentlichen acht Flüsse ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff, übriggebliebene
Staging-Verzeichnisse oder Worker. Je ein Rust-Prozess, vier Modellthreadstarts
und höchstens zwei aktive Modellworker. RSS wird alle 50 ms abgetastet und kann
gemeinsame Speicherseiten mehrfach zählen. Diese Abnahme gilt für acht Flüsse,
nicht für den gesamten Katalog oder Deutschland.

Validierung: **1.184 verschiedene Python-Prüffälle** (524 gezielt, 660 weitere),
**62 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der maschinenlesbare
[Nachweis](migration-proofs/niedersachsen-native-retained-model-metadata-20261017.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen je Fluss,
Artefakthashes, vollständige Buildmetriken und die Grenzen der Messung.
