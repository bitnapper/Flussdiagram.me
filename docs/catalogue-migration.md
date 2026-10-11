# Katalog als nächste Migrationsgrenze

Stand: 11. Oktober 2026. Python bleibt Standard und Referenz. Der optionale Rust-Geometrieworker und ein experimenteller vollständiger Dateiexport sind implementiert; der Regional-Build bleibt Python.

## Messbefund und erste Änderung

Die reale DACH-Messung mit Elbe, Oker und Mühlengraben verwendet einen unveränderten PBF mit SHA256 `4d77dfffe3aa8a11663e854516d4e98331c864f06ee48e58f0444652752623d0`. Drei erfolgreiche Läufe ergeben 750,34 Sekunden Gesamtmedian, davon 133,58 Sekunden für den Aufbau und die Ausgabe des Katalogs in der Abschlussphase. Alle Läufe enthalten 122.468 Kataloggewässer. Diagramme werden nur für die drei ausgewählten Gewässer erzeugt; der räumliche Katalog umfasst weiterhin den gesamten Extrakt.

`catalogue_geometry_seconds` misst `write_catalogue` insgesamt: Gruppierung und Identitäten, Koordinatenaufbereitung, Bounding Boxes, optionalen Gebietsfilter sowie JSON-Encoding und Schreiben. Es ist keine isolierte Messung geometrischer Berechnungen. Der PBF-Import bleibt mit 309,68 Sekunden der größte einzelne Gesamtschritt.

Der Regional-Build erzeugte den vollständigen Katalog zweimal: vor der Gewässerauswahl und erneut vor der Veröffentlichung. Die zweite Konstruktion entfällt jetzt. `catalogue_for_publication` übernimmt den unbeschnittenen Quellkatalog aus denselben unveränderten OSM-Daten, ergänzt `diagram_available` und wendet den Gebietsfilter an. Features, Metadaten und Bounding Boxes werden für die Veröffentlichung getrennt gehalten; Koordinaten bleiben gemeinsam genutzte, unveränderliche Daten. Die Veröffentlichung stehender Gewässer darf ihre Features ergänzen und Verfügbarkeiten ändern, ohne den Quellkatalog zu verändern.

Der eigenständige Katalog-CLI und `write_catalogue` ohne Quellkatalog behalten den bisherigen Aufbauweg. Das ist noch keine Backendauswahl und kein Rust-Fallback. Es gibt keine neue Konfiguration oder Pflichtabhängigkeit. Die reale Zeitersparnis ist noch nicht gemessen; insbesondere sind die gesamten 133,58 Sekunden nicht vermeidbare Doppelarbeit.

## Eingabe- und Ausgabevertrag

Die bestehende Kataloggrenze ist `build_catalogue(OsmDataset, diagram_wikidata_ids, region_bbox)`. Für einen Rust-Prototyp darf daraus eine kleinere, gemessene Teilfunktion ausgewählt werden; die vollständige Hydrologie gehört nicht dazu.

| Eigenschaft | Zu bewahrende Bedeutung |
|---|---|
| Identitäten | Q-, R- und W-IDs und vollständige ganzzahlige OSM-IDs; keine Umbenennung |
| Auswahl | Relationsrollen und verschachtelte Mitglieder wie in Python; `tributary` bleibt aus Relationsgeometrien ausgeschlossen |
| Reihenfolge | Features nach Gruppen-ID, Ways nach OSM-ID, Knoten in Way-Reihenfolge; Segmentreihenfolge erhalten |
| Fehlende Daten | Fehlende Knoten trennen Segmente; keine Verbindung über Lücken; Segmente mit weniger als zwei Koordinaten entfallen |
| Koordinaten | Unveränderte WGS84-lon/lat-Werte; keine Rundung, Vereinfachung oder automatische Korrektur |
| Geometrie | Keine Segmente → `null`, eines → `LineString`, mehrere → `MultiLineString`; Bounding Box aus ausgegebenen Koordinaten |
| Vollständigkeit | Fehlende Ways, Knoten und Unterrelationen bestimmen `geometry_complete` wie bisher |
| Gebiet | Tatsächlicher Linienkontakt mit der geschlossenen Bounding Box; nicht nur überlappende Feature-Bounding-Boxes |
| Veröffentlichung | Ohne Auswahl kein `diagram_available`; sonst explizites Boolean anhand der Q-/R-/W-Identität |

`tests/fixtures/catalogue_reference.json` friert zwölf Python-Ausgaben aus fünf vorhandenen Offline-Fixtures ein, einschließlich Auswahl ohne Diagrammfilter, expliziter Verfügbarkeit und Gebietsfiltern. Die Ursprungsdateien tragen SHA256-Prüfsummen. Quellstand: `b6ab4fa6e77bd59ae67bf533c31ec30eb3459fb1`. Die Tests vergleichen den bisherigen und den wiederverwendenden Python-Pfad mit diesen Referenzen sowie die geschriebenen GeoJSON-Bytes miteinander. Änderungen der Referenz sind gesondert fachlich zu prüfen. Die kleinen Fixtures belegen keine reale DACH-Leistung.

## Erster Rust-Schritt: Segmente und Bounding Boxes

Der reale Wiederverwendungs-Benchmark senkt den Gesamtmedian von 750,34 auf 607,68 Sekunden und die Katalogausgabe beim Abschluss von 133,58 auf 10,35 Sekunden. Der ursprüngliche Katalogaufbau benötigt weiterhin 36,21 Sekunden. Der Katalog bleibt als überschaubare erste Rust-Grenze sinnvoll; Ziel ist die vollständige Migration, nicht nur die Beschleunigung einzelner Engpässe.

`rust/catalogue-geometry` übernimmt zunächst nur die bislang in `_way_segments` und `_bbox` ausgeführte Arbeit. Python gruppiert die Gewässer und überträgt benötigte Ways, Knoten und sortierte Gruppen in einer gemeinsamen Anfrage. Relationsauflösung, Identitäten, Metadaten, Gebietsfilter, GeoJSON-Encoding und Veröffentlichung bleiben vorerst Python. Ein Workerprozess wird pro Katalog gestartet; es gibt keine zusätzliche Parallelisierung.

Das interne JSON-Protokoll verwendet `schema_version: 1`. IDs werden als vorzeichenbehaftete 64-Bit-Ganzzahlen verlustfrei gelesen, Koordinaten als endliche 64-Bit-Fließkommazahlen. Way-Knotenreihenfolge, Segmentreihenfolge und negative Null bleiben erhalten. IDs außerhalb des 64-Bit-Bereichs oder ungültige Anfragen werden ausdrücklich abgelehnt. Fehlende Ways/Knoten werden getrennt gemeldet; die Antwort enthält für jede Gruppe Segmente, fehlende IDs und eine optionale Bounding Box. Diagnosen gehen auf stderr, nur das Resultat auf stdout. Der Python-Adapter prüft Version, Gruppenreihenfolge und die Antwortstruktur.

Der eigenständige Katalog-CLI bietet `--geometry-backend python|rust|compare`, `--rust-command` und `--rust-timeout`. `python` ist Standard und benötigt weder Compiler noch Binary. `rust` ist streng: Fehler, Absturz oder Timeout brechen ab. `compare` prüft exakte Werte und Listenreihenfolge gegen Python, einschließlich negativer Null, und gibt bei Erfolg den Python-Katalog aus. Bei Abweichungen wird kein neuer Katalog geschrieben. Eine bestehende Ausgabe bleibt erhalten. `auto` und eine produktive Regional-Umschaltung sind noch nicht implementiert. Für den Fallback weiterhin ausdrücklich `python` wählen.

Die zwölf eingefrorenen Katalogfälle werden mit dem tatsächlich kompilierten Worker in `rust` und `compare` geprüft. Die vollständigen GeoJSON-Bytes stimmen mit Python überein. Zusätzliche Tests behandeln Lücken, OSM-IDs über 2⁵³, negative Null, falsche Protokollversionen, doppelte IDs, fehlende Binary, Timeout, Absturz, beschädigte Antwort, nichtendliche Zahlen und gezielte Vergleichsabweichungen. Ein separater CI-Job baut Rust; die bisherigen Python-Jobs bleiben ohne Rust-Pflicht bestehen. Die Rust-Abhängigkeiten sind in Cargo.lock fixiert.

## Reproduzierbarer Vergleich

Mit installiertem Rust/Cargo im Repository:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
.venv/bin/python scripts/benchmark-catalogue.py \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --output build/benchmarks/catalogue-rust-20261011.json
```

Der Berichtspfad darf noch nicht existieren. Andere Regionen explizit über wiederholtes `--pbf-input` wählen. Ein kleiner Probelauf ist mit `--osm-input tests/fixtures/muehlengraben_terminal_and_lake.json` statt PBF möglich. Der Compiler wird nicht automatisch installiert.

Das Skript lädt die Eingaben einmal mit denselben Gewässer-/Umgebungsfiltern wie der Regional-Build und baut den vollständigen Katalog dreimal mit jedem Backend, mit wechselnder Reihenfolge. Die Filterausdrücke und geladenen Objektzahlen stehen im Bericht; Verwaltungsgrenzen werden für diesen Katalogvergleich nicht separat importiert. Die Messung enthält die unveränderte Python-Gruppierung, Transport und Prozessstart im Rust-Pfad sowie GeoJSON-Encoding in beiden Pfaden. Eingabeladen und abschließende Hashprüfungen sind getrennt. SHA256 der vollständigen GeoJSON-Bytes muss für alle sechs Ausgaben übereinstimmen. Änderungen an Eingaben, Python-Code oder Rust-Binary machen die Messung ungültig. Der kleine Bericht erfasst Einzel-/Medianzeiten, Eingabe- und Binaryhashes sowie Artefaktgröße. Es werden keine Produktionsartefakte publiziert oder bestehende dist-Verzeichnisse geändert.

Der erste reale Vergleich vom 11. Oktober enthielt wegen des zuvor verwendeten schmaleren Katalogfilters nur 18.430 Gewässer. Alle sechs Ausgaben waren bytegleich; der Median betrug 7,02 Sekunden für Python und 16,07 Sekunden für den Rust-Pfad einschließlich Transport. Diese Messung belegt Parität für den kleineren Datensatz, nicht für alle 122.468 Gewässer des Regional-Builds. Die stark schwankenden Einzelzeiten und die nicht getrennt gemessenen Transport-/Workeranteile erlauben keine Aussage über die reine Rust-Rechenzeit. Der PBF-Filter des Skripts wurde für weitere Vergleiche korrigiert.

Diese Komponentenmessung umfasst weder Plattenschreiben des vollständigen Katalogs noch den gesamten Regional-Build. Sie misst auch nicht den kombinierten RAM-Bedarf beider Prozesse. Die JSON-Übergangsschnittstelle hält vorübergehend zusätzliche Daten im Speicher; ihr realer DACH-Bedarf und mögliche Transportverluste sind noch zu prüfen. Kleine Fixtures belegen keinen Geschwindigkeitsgewinn. Vor einer Standardumschaltung sind daher zusätzlich der Gesamtlauf und der Speicherbedarf zu messen. Python bleibt bis zur Abnahme Referenz und Fallback gemäß [Migrationsplan](rust-migration.md).

## Zweiter Rust-Schritt: vollständiger Dateiexport

Der explizite Benchmarkmodus `--mode export` erweitert die Rust-Grenze um GeoJSON-Featureaufbau, tatsächlichen Linienkontakt mit dem Gebietsfilter, Gesamt-Bounding-Box und Dateiserialisierung. Die Gruppierung, Relationsauflösung, Identitäten und Metadaten werden weiter in Python bestimmt. Der normale Regional-Build und der bisherige Geometrie-/Vergleichsmodus ändern ihr Backend nicht.

Die Anfrage mit `schema_version: 2` enthält zusätzlich Gruppenmetadaten, Generator und optionales Gebiet. Der Worker wird mit `--output` gestartet, schreibt eine neue Datei und antwortet nur mit Protokollversion, Featureanzahl und Bytezahl. Koordinaten werden nicht mehr zurück nach Python übertragen. Der Adapter prüft diese Bestätigung und übernimmt die temporäre Datei erst nach Erfolg; Fehler hinterlassen keine veröffentlichte Ausgabe. Eine bereits vorhandene Zieldatei wird abgelehnt. Das ist eine experimentelle Vergleichsgrenze, keine produktive Backendumschaltung oder automatische Rückfalllogik.

Rust serialisiert Features einzeln, hält aber weiterhin Eingabedaten und aufbereitete Geometrien im Speicher. Auch die große JSON-Anfrage bleibt vorerst bestehen. Weniger Rücktransport ist daher noch kein Beleg für geringeren Gesamtspeicherbedarf oder bessere Laufzeit.

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
.venv/bin/python scripts/benchmark-catalogue.py \
  --mode export \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --output build/benchmarks/catalogue-rust-export-20261011.json
```

Beide Backends schreiben im gemessenen Abschnitt eine temporäre vollständige GeoJSON-Datei auf dasselbe Dateisystem wie der Bericht. Gemessen werden Gruppierung, Transport und Workerstart im Rust-Pfad, Featureaufbau, Encoding und Schreiben einschließlich Schließen der Datei. Es wird kein `fsync` erzwungen. Eingabeladen, erneutes Einlesen und Paritätsprüfung liegen außerhalb der Exportzeit. Die temporären Kataloge werden anschließend entfernt; Produktionsverzeichnisse bleiben unberührt.

Der Bericht kennzeichnet den Vergleich als `canonical_json`: Die Dateien werden eingelesen und mit sortierten Objektschlüsseln erneut kodiert. Die Prüfsummen müssen übereinstimmen. Feature-, Way- und Koordinatenreihenfolge, IDs, Werte und negative Null bleiben exakt; es gibt keine numerische Toleranz. Rust darf Objektschlüssel und die lexikalische Darstellung derselben Fließkommazahl anders schreiben. Zusätzlich enthält der Bericht rohe Dateiprüfsummen und Größen, die deshalb voneinander abweichen dürfen. Im bisherigen Standardmodus `geometry` gilt weiterhin Bytegleichheit. Ein Wert- oder Reihenfolgeunterschied ergibt einen fehlgeschlagenen Bericht ohne erfolgreichen Median.

Alle zwölf eingefrorenen Referenzen werden zusätzlich über den echten Rust-Dateiexport geprüft, einschließlich fehlender Daten und Gebietsfilter. Ergänzende Tests prüfen Linienkontakt statt reiner Bounding-Box-Überlappung, beschädigte Exportbestätigungen und Schutz bestehender Dateien. Benchmarktests erlauben andere Schlüsselreihenfolgen und lehnen veränderte Koordinaten oder Feature-Reihenfolgen ab. Der lokale Fixture-Vergleich ist erfolgreich. Der reale Exportvergleich vom 11. Oktober mit unverändertem DACH-PBF (SHA256 oben) enthält 122.464 Gewässer und sechs identische kanonische Prüfsummen. Der Median beträgt 37,62 Sekunden für Python und 52,50 Sekunden für Rust: 14,88 Sekunden beziehungsweise 39,6 Prozent langsamer. Die rohe Dateigröße ist bei beiden 329.579.464 Bytes; Dateiprüfsummen unterscheiden sich durch die erlaubte Formatierung. Damit ist Parität für diesen großen Katalog belegt, aber keine Beschleunigung. Der gemeinsame RAM-Bedarf bleibt offen.

## Phasenmessung vor der nächsten Portierung

Der Exportvergleich enthält jetzt zusätzlich `phase_seconds` je Lauf und `median_phase_seconds` je Backend. Die Gesamtlaufzeit und die bisherige Paritätsprüfung bleiben erhalten. Im Worker werden Zeiten nur bei der internen Anfrageoption `measure_phases: true` mitgegeben; der gewöhnliche Geometrie- und Dateiexport liefert weiterhin das bisherige Antwortformat. Die Messung fügt keine Laufzeitdaten in die GeoJSON-Datei ein.

| Berichtsfeld | Messgrenze |
|---|---|
| Python: `catalogue_build_seconds` | Vollständiger Katalogaufbau einschließlich Gruppierung, Geometrie und Metadaten |
| Python: `file_json_seconds` | JSON-Encoding einschließlich abschließendem Zeilenumbruch |
| Python: `file_write_seconds` | Text-Encoding, Schreiben und Schließen der Datei |
| Rust-Pfad: `grouping_seconds` | Python-Gruppierung einschließlich Relationsauflösung und Way-Komponenten |
| Rust-Pfad: `request_preparation_seconds` | Erstellen der benötigten Knoten/Way/Grupplisten und Metadaten in Python |
| Rust-Pfad: `request_json_seconds` | JSON-Encoding der Workeranfrage in Python |
| Rust-Pfad: `worker_call_seconds` | Gesamter subprocess-Aufruf einschließlich Start, Pipe-Übertragung, Workerarbeit und Ende |
| Rust-Pfad: `reply_json_seconds` | Prüfen des Exitcodes und JSON-Decoding der kleinen Antwort |
| Rust-Pfad: `export_finalize_seconds` | Prüfen der Bestätigung und Übernahme der temporären Datei |
| Worker: `rust_receive_seconds` | Lesen und JSON-Decoding von stdin; enthält Wartezeit auf Pipe-Daten |
| Worker: `rust_geometry_seconds` | Protokoll-/Datenvalidierung, Metadatenvorbereitung, Geometrie- und Bounding-Box-Aufbau |
| Worker: `rust_file_seconds` | Featureaufbau, Gebietsfilter, Gesamt-Bounding-Box, JSON-Encoding, Schreiben und Flush |

Die drei `rust_*`-Zeiten liegen **innerhalb** von `worker_call_seconds`; sie dürfen nicht zusätzlich zur Elternzeit addiert werden. Rust-Einlesen ist keine isolierte CPU-Messung des Decoders. Kleinere nicht erfasste Reste entstehen unter anderem durch Verzeichnisverwaltung, Datenfreigabe und Prozessabschluss. Phasenmediane stammen möglicherweise aus unterschiedlichen Läufen und sind ebenfalls keine additive Zerlegung des Gesamtmedians. Es wird weder `fsync` erzwungen noch RAM gemessen.

Für den nächsten realen Vergleich nach Aktualisierung und Neubau des Workers:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
.venv/bin/python scripts/benchmark-catalogue.py \
  --mode export \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --output build/benchmarks/catalogue-rust-export-phases-20261011.json
```

Dieser Phasenvergleich ist abgeschlossen; für die nächste Messung gilt der folgende Rohdatenmodus. Ein Regional-Build ist dafür nicht erforderlich.


## Dritter Rust-Schritt: Gruppierung, Relationsauflösung und Metadaten

Der reale Phasenbericht vom 11. Oktober bestätigt erneut alle 122.464 Gewässer und dieselbe kanonische Prüfsumme. Gesamtmediane: Python 38,00 Sekunden, Rust-Pfad 50,58 Sekunden. Im bisherigen Rust-Pfad benötigen Python-Gruppierung und Anfragevorbereitung gemeinsam 33,73 Sekunden (Median ihrer Summe je Lauf), Anfrage-Encoding 7,75 Sekunden und der Worker-Aufruf 8,24 Sekunden. Innerhalb des Workers entfallen 2,78 Sekunden auf Geometrie und 3,43 Sekunden auf Dateiausgabe. Gruppierung und Vorbereitung verschieben Zeit zwischen den Läufen, bleiben zusammen jedoch ähnlich; eine mögliche Speicherbereinigung ist nicht als Ursache nachgewiesen.

`--mode raw-export` übergibt rohe OSM-Records an Rust. Rust entscheidet über Relationsklassifikation, Zulässigkeit einer OSM-only-Relation, verschachtelte Mitglieder einschließlich Zyklen und fehlender Relationen, Ausschluss der Rolle `tributary` aus Kataloggeometrie, Abdeckung benannter Ways durch Relationen, verbundene gleichnamige Way-Komponenten, Q-/R-/W-Identitäten, Namen, Gewässertypen und Diagrammverfügbarkeit. Anschließend verwendet es denselben Geometrie- und Dateiexport wie der vorherige Schritt. Die bisherigen Modi `geometry` und `export` bleiben zur Gegenprüfung erhalten; der Regional-Build bleibt Python.

Der Transport verwendet intern Anfrageversion 3 und `--raw-output`; die kleine Exportbestätigung bleibt Version 2. Python wählt nur eine konservative Datenobergrenze: alle Ways der Katalogtypen und sämtliche vorhandenen Way-Mitglieder aller geladenen Relationen, alle geladenen Relationen sowie die verfügbaren Knoten dieser Ways. Die Way-Mitgliedschaft wird ohne Gruppenentscheidung gesammelt, einschließlich untergeordneter Relationen im Datensatz. Tags und Mitglieder werden unverändert übertragen, Referenzen auf Ganzzahlen normalisiert. Fehlende Objekte werden nicht erfunden.

Ein Detail der Python-Semantik bleibt ausdrücklich in der Übergabe: pro Way der Namensschlüssel `(name or '').strip().casefold()`. Damit hängt die Zusammenfassung nicht von einer anderen Unicode-Version in Rust ab. Das ist noch keine vollständige Entfernung von Python: Datensatzimport, konservative Transportauswahl, Unicode-Normalisierung und Orchestrierung bleiben Python. Der Worker ordnet die Komponenten und bestimmt ihre Metadaten selbst; im neuen Pfad werden die Python-Gruppierungs-/Metadatenfunktionen nicht aufgerufen.

Die Anfrage wird Objekt für Objekt in eine temporäre UTF-8-JSON-Datei geschrieben und über stdin gelesen. Dadurch entsteht keine zusätzliche vollständige Liste von Python-Transport-Dictionaries und kein kompletter Anfrage-String. Node-ID-Sets, Way-Referenzlisten und die geladenen OSM-Daten bleiben vorhanden. Rust liest weiterhin den gesamten relevanten Datensatz in den Speicher. Dateiübergabe statt Pipe-Encoding verändert die Transportkosten; der Benchmark misst diesen Aufwand mit, verspricht aber keinen Geschwindigkeits- oder RAM-Gewinn.

`raw_request_file_seconds` umfasst Auswahl, Namensnormalisierung, JSON-Encoding, Text-Encoding und Schreiben/Schließen der Anfrage. `worker_call_seconds` umfasst den gesamten Worker. Darin liegen `rust_receive_seconds`, neu `rust_grouping_seconds`, `rust_geometry_seconds` und `rust_file_seconds`. `export_finalize_seconds` umfasst Antwortprüfung und Dateiübernahme. Die Anfrage und die Ausgabe werden nach jeder Messung entfernt. Zeit für Datenfreigabe und Aufräumen gehört zum Gesamtvergleich, soweit sie innerhalb des Exportaufrufs liegt; Phasen sind weiterhin nicht doppelt zu addieren.

Die zwölf eingefrorenen Referenzen bestehen auch im Rohdatenpfad. Zusätzlich prüfen 24 reproduzierbare Vergleichsdatensätze Rollen, verschachtelte/zyklische Relationen, fehlende Ways/Knoten/Relationen, Unicode-Namen, Strukturrelationen, OSM-only-Fälle, Identitäten, Diagrammverfügbarkeit und Gebietsfilter. Tests blockieren dabei die Python-Gruppierungsfunktionen ausdrücklich. Fehler/Timeouts sowie vorhandene Ausgaben hinterlassen keine veröffentlichte neue Datei; temporäre Anfragen werden aufgeräumt. Bestehende Referenzen wurden nicht geändert.

Nach Aktualisierung und Neubau des Workers bitte denselben PBF verwenden:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
.venv/bin/python scripts/benchmark-catalogue.py \
  --mode raw-export \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --output build/benchmarks/catalogue-rust-raw-export-20261011.json
```

Der Berichtspfad muss neu sein. Für die Auswertung genügt dieser JSON-Bericht. Die Rohdaten-Anfrage benötigt temporären freien Plattenplatz; weder vorhandene dist-Dateien noch der PBF werden geändert. Nach realer Parität folgen Import/Transport und die spätere produktive Integration mit explizitem Python-Fallback gemäß [Migrationsplan](rust-migration.md).
