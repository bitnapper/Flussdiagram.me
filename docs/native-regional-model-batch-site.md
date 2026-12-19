# Native Modell-Batches im regionalen Website-Build

Der regionale Website-Build kann fertige Modelle aus dem seriellen Rust-Batch
übernehmen. Der Schalter ist experimentell und standardmäßig aus:

```bash
python -m flussdiagramme.regional \
  --pbf-input niedersachsen.osm.pbf \
  --model-backend native --regional-backend native \
  --structural-qa-backend rust --jobs 1 \
  --native-model-batch-size 4 \
  --rust-command ./rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --wikidata-id Q1644 --wikidata-id Q701512 --wikidata-id Q89992007 \
  --layout-preset metro --output dist-native-batch
```

Es reicht der Worker aus dem Modell-Batch-Schritt #452. Dieser Integrationsschritt
ändert keine Rust-Quellen und erfordert gegenüber #452 keinen weiteren Rust-Build.
Ältere Worker müssen mit `cargo build --release --manifest-path
rust/catalogue-geometry/Cargo.toml` aktualisiert werden. `osmium` wird weiterhin
benötigt. Mehrere PBF-Eingaben und die bestehenden nativen Vorbereitungsvarianten
bleiben möglich.

Optional kann jetzt [begrenzte Rust-Modellparallelität](native-model-parallel.md)
mit `--native-model-workers N` aktiviert werden. Dafür ist ein neuer Worker
erforderlich; die folgenden Hinweise zum bisherigen Worker gelten für den
seriellen Betrieb.

Die Python-API heißt `build_regional_site(..., regional_backend="native",
model_backend="native", jobs=1, native_model_batch_size=4, rust_command=...)`.
Der Wert 0 schaltet die Integration aus; 1–1024 aktiviert sie. Ein explizites
`jobs=1` ist erforderlich. `auto` und mehrere Jobs werden vor dem Regionsimport
abgelehnt. Ohne `--native-model-workers N` bleibt die Modellberechnung seriell. Der bestehende parallele
Regionalpfad und dessen optionale Worker-Wiederverwendung bleiben separat.

## Ablauf und Cache

Anforderungen werden wie bisher nach Fluss-ID sortiert und dedupliziert.
Je höchstens N angeforderten Flüssen werden zunächst Adapterdatensätze,
Linkzuordnungen und Renderfingerabdrücke vorbereitet. Vollständige
Rendercache-Treffer und zurückgestellte Flüsse gehen nicht in den Rust-Batch.
Bei ausschließlich wiederverwendeten Flüssen erfolgt kein Modell-Batch-Aufruf.

Rust erhält die verbleibenden Flüsse gemeinsam und berechnet Auswahl, Graph und
Modell. Python ruft die fertigen Modelle mit kompakten Publikationsfakten ab; die einzelnen Python-Aufrufe
zum Halten des Flussdatensatzes und die bisherigen sieben Modell-RPCs entfallen.
Der Batch erzeugt den temporären Flussdatensatz innerhalb von Rust weiterhin. Metadaten, QA, SVG, GeoJSON, Standalone-Export und globale
Veröffentlichung verwenden dieselben Adapter wie der bisherige native Ablauf.
Die Aufrufe zur Vorbereitung der Adapterdatensätze und Fingerabdrücke bleiben
Python-gesteuert. Die Migration der gesamten Regionalsteuerung ist damit noch
nicht abgeschlossen.

Die reine Batch-Konfiguration verändert den fachlichen Backendfingerabdruck
nicht. Ein Wechsel zwischen aus/ein oder verschiedenen Batchgrößen kann daher
innerhalb derselben Code-/Worker-Version bestehende Rendercache-Einträge
wiederverwenden. Änderungen am Generatorcode, Worker oder fachlichen Optionen
invalidieren den Cache weiterhin nach dem bisherigen Vertrag. `--resume` bleibt
für native Backends gesperrt; `--incremental` wird unterstützt.

Vor einer Neuberechnung wird der alte Renderzustand entfernt. Ein Fluss mit
Modell- oder Renderfehler erhält keinen neuen gültigen Cache-Eintrag. Ergebnisse
werden in derselben Anforderungsreihenfolge wie zuvor erfasst; ein einzelner
Fehler verhindert die Veröffentlichung nachfolgender erfolgreicher Flüsse nicht.

## Fehler und Besitz

Der native Batch sammelt Modellfehler pro Fluss. Der regionale Bericht übernimmt
die bisherigen Felder `status`, `error_type` und `message`; neue interne
Batchinformationen gelangen weder in `river.json` noch in den fachlichen
`build-report.json`. Erfolgreiche Modelle werden genau einmal veröffentlicht,
anschließend werden ihre gehaltenen Ergebnisse freigegeben. Auch bei einem
Fehler der Ausgabe oder eines Abschluss-Hooks werden noch gehaltene Ergebnisse
freigegeben. Caller-eigene Worker, Quellen und fremde Handles behalten ihren
Besitzvertrag. Der Regionaltreiber gibt seine eigene Quelle wie bisher frei.

Ein ganzer fehlgeschlagener Batch-Aufruf wird allen betroffenen offenen Flüssen
als Fehler zugeordnet. Es gibt keine automatische Wiederholung und keinen
Fallback auf die alte Modellkette. Der bestehende Worker-Timeout gilt für den
ganzen Modell-Batch (1800 Sekunden), nicht für jeden einzelnen Fluss. Bei
Timeout/Prozessabbruch beendet die Session den Worker; eine solche Session wird
nicht automatisch neu gestartet. Freigabe-/Publikationsfehler können den
Gesamtbau abbrechen, wenn eine sichere Fortsetzung nicht möglich ist.

Fehlerfeedback: den Aufruf, die betroffene Fluss-ID und den Eintrag aus
`build-report.json` schicken; bei einem Gesamt-Abbruch zusätzlich stderr.
Für Laufzeit-/Batchfragen `build-metrics.json` und bei Bedarf
`build-metrics-details.json.gz` beilegen.

## Speicher und Messwerte

Die Größe begrenzt die Zahl gleichzeitig vorbereiteter Adapterdatensätze und
fertiger nativer Ergebnisse pro Anforderungsgruppe. Das kann mehr RAM als der
bisherige serielle Einzelmodellpfad benötigen. Mit einer kleinen Größe beginnen;
1 verarbeitet weiterhin jeweils nur einen Fluss, übernimmt aber dessen Modell
über die Batch-Schnittstelle. Der Standard bleibt 0, bis eine breitere Abnahme
eine Standardumschaltung rechtfertigt.

Das vorhandene `--native-cache-mib` budgetiert gehaltene Rust-Daten, Indizes,
Zwischenzustände und Ergebnisse gemeinsam. Python-Adapterdaten, temporäre
Berechnungsallokationen und Allocatorseiten gehören nicht zu dieser Grenze.
Sie ist keine Gesamt-RSS-Grenze. Frühere erfolgreiche Ergebnisse können Budget
für spätere Modelle im selben Batch belegen. Budgetfehler bleiben Flussfehler;
der Treiber wiederholt sie nicht automatisch mit kleinerer Batchgröße.

`build-metrics.json` enthält die konfigurierte Größe, Anzahl und Gesamtdauer der
Modell-Batch-Anfragen sowie die Anzahl fehlgeschlagener ganzer Anfragen. Diese
Zusammenfassung wächst nicht mit einer vollständigen Liste aller Anfragen.
Die komprimierten Flussdetails enthalten je neu berechnetem Fluss
`native_model_batch` mit Batchnummer, tatsächlichen Rust-Phasendauern und
`allocated_batch_seconds`. Die gesamte gemessene Batch-Aufrufdauer wird für die
bestehende Fluss-Gesamtzeit **gleichmäßig** auf seine offenen Flüsse verteilt;
diese Zuteilung ist keine isolierte Laufzeitmessung je Fluss. Batchnummern und
Zähler stehen außerhalb der aufsummierten Phasenzeitfelder.

Das Einlesen/Decodieren des bereits fertigen Modells heißt
`native_model_decode_seconds`; die Rust-Berechnung ist in den Batchdaten erfasst.
Die bisherige übergreifende Renderphase enthält den gesamten Ablauf weiterhin.
Benchmarkskript, CLI und Python-API geben den neuen Schalter weiter.

## Validierung

Lokal bestehen 647 gezielte Python-/Integrationstests einschließlich
Veröffentlichung aus Datensätzen/PBFs/nativer Vorbereitung, Standalone-SVGs,
Caller-Besitz, komplettem und gemischtem Cache, Zurückstellungen,
Fluss-/Request-/Render-/Hook-/Publikationsfehlern, CLI-Eingabeprüfung und
Benchmarkweitergabe. Die Tests vergleichen alle veröffentlichten Dateien gegen
den bisherigen nativen Ablauf; interne Cache-/Zeit-/Berichtsdateien werden
separat geprüft. Die gesamte Python-Suite und die unveränderten Rust-Tests
wurden für diesen Integrationsschritt nicht erneut ausgeführt.

Die reale Abnahme mit acht ausgewählten Niedersachsen-Flüssen, frischen
Website-Ausgaben und der Reihenfolge aus/ein/ein/aus steht unter
`docs/migration-proofs/niedersachsen-regional-model-batch-20261017.json`.
Sie ersetzt keine Abnahme aller regionalen Flüsse oder eines Deutschland-Builds.
Begrenzte Rust-Parallelität ist [optional verfügbar](native-model-parallel.md).
Weitere Ressourcensteuerung und eine vollständige native
Cache-/Fortsetzungs-/Publikationssteuerung bleiben offen.

Die reale Abnahme verwendet dieselbe gepinnte Niedersachsen-PBF und acht Flüsse:
Leine, Elbe, Ise, Ilmenau, Böhme, Oker, Innerste und Mühlengraben. Alle Läufe
verwenden Metro, `jobs=1`, native Strukturprüfung und `native-cache-mib=6144`;
Batchgröße 0/4/4/0, ohne Cache-Wiederverwendung und ohne parallele Tests/Builds.

| Frischer Website-Build | CLI-Dauer | Gemessener Prozessbaum-Peak-RSS |
| --- | ---: | ---: |
| Bisheriger Ablauf, 1 | 122,202 s | 3,353 GiB |
| Batchgröße 4, 1 | 111,739 s | 3,526 GiB |
| Batchgröße 4, 2 | 113,176 s | 3,528 GiB |
| Bisheriger Ablauf, 2 | 115,156 s | 3,335 GiB |

Alle 607 öffentlichen Dateien sind in vier Läufen bytegleich; der fachliche
Buildbericht ebenfalls. Nur Zeit-/Metrik-/interne Cachedateien werden separat
behandelt; aus dem fachlichen Bericht wird ausschließlich `slowest_phase`
entfernt. Alle acht Flüsse sind erfolgreich, ohne Rendercache-Treffer,
Speicherschutzabbruch oder temporäre Artefaktreste. Auch die erneute Prüfung
nach Abschluss aller Läufe findet keine geänderten Dateien, Artefaktreste oder
verbliebenen beobachteten Rust-Worker.

Im Mittel 118,679 → 112,457 Sekunden (−5,2 %) bei +5,5 % gemessenem
Prozessbaum-Peak-RSS. Zwei Läufe je Modus und die Streuung des Referenzablaufs
belegen keinen allgemeinen Vorteil. Die Speicherwerte sind im Abstand von
50 ms gemessene Summen residenter Seiten von CLI und beobachteten Kindern;
geteilte Seiten können mehrfach zählen. Der Standardschalter bleibt aus.


Die aktuelle Batch-Publikation verwendet eine
[kompakte Publikationsansicht](native-model-publication-view.md), statt den
vollständigen Graphen nach Python zu übertragen und zu rekonstruieren. Dafür
ist ein neuer Rust-Worker mit Schema 87 erforderlich. Die Modell-Batch-Aufrufe
bleiben Schema 85/86; ihre Budget-/Fehlerverträge bleiben erhalten.
