# OSM-Metadaten mit gehaltenem Batch-Modell

Die native Publikation fertiger Website-Batches verwendet Schema 89
(`model_metadata`) für die Auswahl öffentlicher OSM-Objekte und ihrer Rollen.
Der Aufruf enthält den caller-eigenen Ergebnisschlüssel, die Flusskennung und
nur noch die verfügbaren OSM-IDs und Relationseigenschaften des Ausgabeadapters.
Modellreferenzen und Hauptlauf-Way-IDs werden direkt aus dem gehaltenen
`{graph, model}`-Ergebnis gelesen. Die bestehenden Schema-43-Auswahlregeln und
der Python-Befunddecoder werden gemeinsam verwendet.

Die Objektauswahl stammt weiterhin exakt aus dem Python-Publikationsdatensatz.
Tags einschließlich opaker Werte und ihrer ursprünglichen Schlüsselreihenfolge
werden dort unverändert ergänzt. Weder Tags noch die übrigen OSM-Objektattribute
müssen für diese Rollenauswahl nach Rust übertragen werden. Der Aufruf übernimmt
keinen Besitz, erzeugt keinen Halteschlüssel und verändert die Budgetbuchung
nicht. Identität, Schema und Ergebnishülle werden vor der Auswahl geprüft;
R-/W-Kennungen verwenden bei null `wikidata_id` die öffentliche `river_id`.

Die Option ist automatisch bei gehaltenen nativen Modellen mit nativen
Metadaten aktiv; der API-Vergleichsmodus `metadata_backend="compare"` prüft die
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
