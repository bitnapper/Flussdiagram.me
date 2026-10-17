# Metadaten-Rollenplan ohne vollständige OSM-ID-Listen

Die Publikation gehaltener nativer Batch-Modelle verwendet Schema 90
(`model_metadata_plan`). Python sendet nur noch die Relationseigenschaften der
exakten Publikationsauswahl sowie Ergebnis-Key und Flusskennung. Vollständige
Knoten-, Way- und Relations-ID-Listen werden nicht mehr aufgebaut oder übertragen.
Rust liest Modell und Hauptlauf-Way-IDs aus dem gehaltenen Ergebnis und erstellt
einen geordneten Plan aller referenzierten Objekte samt Rollen.

Python validiert jede Planzeile vollständig: Schema, Objekttyp, ganzzahlige ID,
strenge Sortierung, Eindeutigkeit sowie erlaubte und eindeutig sortierte Rollen.
Erst danach entfernt es Objekte, deren ID im jeweiligen Publikations-Dictionary
fehlt, und ergänzt unveränderte Tags in ihrer ursprünglichen Schlüsselreihenfolge.
Auch fehlende Kandidaten dürfen keine ungültigen Rollen oder doppelte Zeilen
verbergen. Schema 90 ist im Antwortdecoder ausdrücklich vom bisherigen Schema 1
getrennt; dessen freier Aufruf weist unbekannte Objekt-IDs weiterhin zurück.

Die Rollen werden je Objekt vereinigt. Der Abgleich mit der verfügbaren
Objektauswahl kann deshalb nach der Vereinigung erfolgen: Er entfernt nur ganze
Datensätze und ändert keine Rollen der verbleibenden Objekte. Die gleichen
Rust-Auswahlregeln und die gleiche Projektion gehaltener Modelle bedienen
Schema 43, 89 und 90. Schema 89 bleibt für direkte Aufrufe mit vollständiger
Verfügbarkeit erhalten. Die native Publikation verwendet automatisch Schema 90;
Python-Metadaten, freie Modelle und Standards bleiben unverändert.

Der lesende Aufruf erzeugt keine Halteschlüssel und verändert weder Eigentümer
noch Budgetbuchung. Schema, Modellidentität und Ergebnishülle werden vor der
Auswahl geprüft; R-/W-Identitäten bleiben erhalten. Der Vergleichsmodus prüft die
vollständige fertige Metadatenliste gegen Python. Ein nachträglich fachlich
verändertes Python-Modell muss weiterhin über den freien Aufruf geprüft werden.
Ein neu gebauter Worker mit Schema 90 ist erforderlich, ohne stillen Fallback.

Relationseigenschaften werden weiterhin übertragen, ebenso vollständige Modelle
und kompakte Topologiefakten über Schema 87 für die Ausgabe. Ein Rollenplan kann
mehr Kandidaten als die fertige Metadatenliste enthalten. Die Antwortgrößen werden
daher zusammen mit den Anfragegrößen gemessen. OSM-Ausgabeadapter und der bis zum
Drop gehaltene vollständige Graph bleiben bestehen; das Haltebudget sinkt nicht.

## Validierung

Ein Rust-Test vergleicht für alle 64 Verfügbarkeitsteilmengen eines kleinen
Beispiels die vollständige Auswahl mit dem nachträglich gefilterten Rollenplan.
Python prüft Rollen- und Tagparität, Referenzmodelle aus seriellen und parallelen
Batches, geänderte Publikationsauswahlen, fehlende und ungültige Planzeilen,
Besitz/Budget bei Fehlern und das Unterlassen vollständiger Knoten-/Way-Enumeration.
Die vorhandene Metadaten-, QA-, Publikations- und Batch-Integration bleibt Teil
der Prüfung.

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
