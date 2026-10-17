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


### Reale Abnahme vom 17. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF, denselben Quellstand
und dasselbe Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads,
ein Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf ersetzt ausschließlich den Planaufruf durch Schema 89 mit allen
verfügbaren IDs und passt dessen Antwortschema für den gemeinsamen Decoder an.
Die Messung erfasst die tatsächlichen Schema-89-/90-Frames vor dieser Anpassung.
Kompakte Publikationsansicht und gehaltene Modell-QA sind in beiden Läufen gleich.

| Messgröße | Schema 89 | Rollenplan, Schema 90 |
| --- | ---: | ---: |
| Metadaten-Anfrageframes | 10.425.237 Byte | 105.497 Byte |
| Metadaten-Antwortframes | 234.901 Byte | 244.042 Byte |
| Anfrage und Antwort zusammen | 10.660.138 Byte | 349.539 Byte |
| CLI-Wallzeit | 104,197 s | 101,076 s |
| Summe Metadaten-Phasen | 0,258 s | 0,036 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,456 GiB | 4,455 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlichen Metadaten-Frames einschließlich Hülle und Zeilenende sinken
in beiden Richtungen zusammen um **10.310.599 Byte / 96,721 %**.
Die Anfragen allein sinken um 98,988 %; jeder Fluss hat
kleinere Anfragen und insgesamt weniger Metadaten-Framebytes. Gemessen wird nur
die Metadaten-Rollenauswahl, nicht der gesamte IPC-Verkehr. Ein einzelnes Messpaar
belegt keinen allgemeinen Geschwindigkeits- oder Skalierungsgewinn.

Alle 608 öffentlichen Dateien stimmen zwischen den Läufen und mit dem vorherigen
Metadatennachweis bytegenau überein. Die Buildberichte sind nach Entfernung
lediglich von `slowest_phase` gleich. Beide Läufe veröffentlichen acht Flüsse ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff, übriggebliebene
Staging-Verzeichnisse oder Worker. Je ein Rust-Prozess, vier Modellthreadstarts
und höchstens zwei aktive Modellworker. RSS wird alle 50 ms abgetastet und kann
gemeinsame Speicherseiten mehrfach zählen. Die Abnahme gilt für acht Flüsse,
nicht für den gesamten Katalog oder Deutschland.

Validierung: **1.199 verschiedene Python-Prüffälle** (539 gezielt, 660 weitere),
**63 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der maschinenlesbare
[Nachweis](migration-proofs/niedersachsen-native-metadata-role-plan-20261017.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen beider
Richtungen je Fluss, Artefakthashes, vollständige Buildmetriken und Messgrenzen.
