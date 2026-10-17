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
