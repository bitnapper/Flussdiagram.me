# Kompakte Publikationsansicht gehaltener Modelle

Der Website-Build mit aktivierten nativen Modell-Batches holt jetzt das Modell
und eine kompakte Topologieansicht aus dem Worker. Zuvor wurde zusätzlich der
vollständige Graph übertragen und in Python als ungerichteter Graph sowie
Richtungsgraph rekonstruiert. Die bestehenden Publikationsadapter brauchen davon
nur Knoten-/Kantenzahlen, Hauptlauf-Way-IDs und Hauptlauf-Kanten für Metadaten,
QA und die Fortschrittsmeldung.

## Verwendung und Vertrag

Ein neuer Rust-Build ist erforderlich:

```bash
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Der bestehende Schalter `--native-model-batch-size N` aktiviert den Weg im nativen
Website-Build mit `--jobs 1`. `--native-model-workers N` kann weiterhin zusätzlich
genutzt werden. Es gibt keinen weiteren Schalter; der Batchmodus bleibt
standardmäßig aus. Stufenweise native Modelle, reine Modell-APIs und der
separate Modellexporter behalten ihre bisherigen Graph-/Modell-Verträge.

Die Session-Operation `model_publication(key, river_id)` verwendet Schema 87.
Der Schlüssel muss einen fertigen Batchwert mit `graph` und `model` enthalten.
Vor der Antwort prüft Rust die erwartete Flussidentität. Öffentliche
Nicht-Wikidata-Modelle verwenden `river_id` bei leerem `wikidata_id`; diese
R-/W-Identitäten werden wie beim bestehenden Python-Modellleser aufgelöst.

Die Antwort enthält `schema_version`, `river_id`, `model` und `graph`. Letzteres
enthält ausschließlich `node_count`, `edge_count`, `main_way_ids`,
`main_way_parts` und `main_edge_order`. Die Historie der Way-Menge und die
Kantenreihenfolge erhalten die bestehende Python-Set-Konstruktion. Kantenattribute,
Richtungsstimmen, vollständige Knotenreihenfolge und Seitennetz-Topologie bleiben
im Worker. Der kompakte Decoder prüft Größen, IDs, Set-Historie und Hauptkanten.
Er erzeugt keinen NetworkX-Graphen und behauptet keine vollständige
Graphvalidierung verworfener Attribute.

`read_retained_native_publication` liefert einen `PublicationGraph` mit diesen
Publikationsfakten und das übliche `RiverModel`. Das Objekt ist kein
`GraphResult`; es besitzt keinen vollständigen Graphen. Die Website-Pipeline
verwendet es für Fortschrittszahlen, Metadaten und Modell-QA. Die QA-Backends
Python, Rust und Compare verwenden dort dieselben Hauptlaufdaten wie bisher.
Die Python-QA kann für ihre eigene Konnektivitätsprüfung weiterhin einen kleinen
Hauptlaufgraphen erzeugen; der vollständige Ergebnisgraph wird nicht rekonstruiert.
Der frühere `read_retained_native_model` hat keine produktiven Aufrufer mehr.
Er liegt jetzt unverändert in `tests/native_model_reference.py` für die
Vollgraph-Vergleiche und die Prüfung der Handle-Eigentümerschaft. Die weiterhin
verwendeten allgemeinen Modell-APIs in `native_model` bleiben erhalten.

Die Projektion verändert oder löscht keine gehaltenen Werte, legt keine
zusätzlichen Handles an und ändert das Haltebudget nicht. Der aufrufende
Batchkontext besitzt und bereinigt weiterhin seine Ergebnis-Handles. Fehler
beim Lesen oder Veröffentlichen führen durch dieselben vorhandenen
Bereinigungswege. Es gibt keinen Fallback zum vollständigen Getter und keinen
Retry bei älteren Workern ohne Schema 87.

## Grenzen

Das vollständige Modell wird weiterhin übertragen, weil die bisherigen
Ausgabeadapter es benötigen. Auch die OSM-Adapterdaten bleiben in Python.
Hauptlaufdaten werden für die bisherige native QA teilweise wieder an Rust
gesendet. Der vollständige Ergebnisgraph bleibt bis zum Freigeben des Handles
im Rust-Store; dessen geschätztes Haltebudget wird durch die Projektion nicht
kleiner. Dies ist ein Schritt zur Verringerung der Rückübertragung, keine
vollständig native Publikationspipeline.

## Prüfung und Messmethode

Referenzfälle prüfen identische Modelle, Graphgrößen sowie Iterationsreihenfolgen
der Hauptlauf-Way- und Kantenmengen für serielle und parallele Batches. Synthetische
QA-Fälle vergleichen alle drei Backends anhand derselben Publikationsfakten.
Pipeline-Tests verbieten vollständige Getter und Graphrekonstruktion und
vergleichen JSON, GeoJSON und SVG. Weitere Prüfungen decken ungültige Ansichten,
Identitätsfehler, fremde Handles und unveränderte Store-Zähler ab. Ein Test misst
die tatsächlich empfangenen Antwortframes und zeigt, dass die kompakte Antwort
unter ein Limit passen kann, das den vollständigen Graphgetter ablehnt.

Für die reale Abnahme verwendet ein kontrollierter Python-Leser im Referenzlauf
den unveränderten vollständigen Getter und hält dessen Graphobjekte bis zum Ende
der Publikation am Leben. Der Vergleichslauf verwendet die neue kompakte Ansicht.
Beide Läufe verwenden denselben neuen Worker, zwei Modellthreads, Batchgröße 4
und frische Ausgabeordner. Die Trace-Hülle protokolliert nur Fluss-ID und Größe
der tatsächlich empfangenen Antwortframes; sie wird in beiden Läufen verwendet.
Die vollständigen Quelltexte der Messhülle und des Samplers stehen im Nachweis.
Ein solcher Vergleich isoliert den Leserwechsel, ist aber kein Lauf gegen ein
historisches Binary und keine allgemeine Skalierungsabnahme.


Die lokale Validierung besteht aus 241 direkten Publikations-/Batch-/
Parallelitätstests und 765 weiteren nativen Graph-, QA-, Pipeline- und
Integrationstests ohne Überschneidung der Testdateien: insgesamt 1.006 Fälle.
Dazu bestehen 62 Rust-Tests, rustfmt und Clippy mit `--all-targets -D warnings`.
Die vollständige Python-Suite wurde nicht erneut ausgeführt. R-/W-Identitäten
sind durch Referenzfälle und einen Rust-Test abgesichert.


## Reale Abnahme

Zwei frische Website-Builds mit acht Niedersachsen-Flüssen, nativer
Strukturprüfung, Batchgröße 4, zwei Modellthreads, `jobs=1` und
`native-cache-mib=6144` bestehen. Beide verwenden dieselbe gepinnte PBF und
denselben neuen Worker. Währenddessen liefen keine anderen Tests oder Builds;
Generator und Binary blieben unverändert.

| Leser | Modell-Antwortframes, Bytes | CLI-Dauer | Prozessbaum-Peak-RSS |
| --- | ---: | ---: | ---: |
| Vollständiger Getter und Graphrekonstruktion | 29.329.610 | 123,217 s | 4,516 GiB |
| Kompakte Publikationsansicht | 1.808.307 | 102,961 s | 4,456 GiB |

Das sind **93,8 % weniger tatsächlich empfangene Bytes für die acht
Modellantworten**, einschließlich Antwortumschlägen und Zeilenabschluss.
Jeder einzelne Fluss benötigt weniger Antwortbytes. Dies ist keine Aussage
über den gesamten IPC-Verkehr oder sämtliche Pipeline-Datensätze. Die
aufsummierte gemessene Modelllesephase sinkt in diesen Läufen von 8,071 auf
0,084 Sekunden. CLI- und Speicherwerte stammen aus je einem Lauf und belegen
keine allgemeine Beschleunigung oder Skalierung; die RSS-Summe wird alle 50 ms
gemessen und kann geteilte Seiten mehrfach zählen.

Alle acht Flüsse sind erfolgreich, ohne Cache-Treffer, fehlgeschlagene
Batchanfragen oder Speicherschutzabbruch. Alle 608 öffentlichen Dateien sind
zwischen beiden Läufen und zum vorherigen Nachweis bytegleich. Fachliche
Berichte stimmen nach Entfernung ausschließlich von `slowest_phase` überein.
Nach Abschluss erneut gehashte Dateien bleiben unverändert; es gibt keine
temporären Artefakte oder verbliebenen beobachteten Worker-Prozesse. Beide
Läufe verwenden einen Rust-Prozess und vier Modellthreadstarts in zwei Batches.

Dies ist eine Abnahme für acht Flüsse, nicht für alle 12.117 Katalogeinträge
oder Deutschland. Rohdaten, Dateihashes, tatsächliche Antwortframe-Größen je
Fluss, Runtime-/Quell-/Workerhashes und vollständige Messquelltexte:
`docs/migration-proofs/niedersachsen-native-model-publication-view-20261017.json`.
