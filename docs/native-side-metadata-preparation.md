# Wiederverwendete Metadatenindizes im nativen Seitennetz

## Vertrag

Schema 79 (`dataset_model_side_networks`) bereitet die Metadatenindizes für das
bereits orientierte Seitennetz einmal je Gewässer vor. Der Kontext entsteht erst
bei der ersten Pfadgruppe und lebt ausschließlich im aktuellen Modellauftrag.
Gewässer ohne Gruppen erzeugen keinen Kontext. Es gibt keinen globalen Cache und
keine zusätzlichen gehaltenen Protokollwerte.

Unverändert bleiben die gerichteten `(a,b)`-Kantenschlüssel, Way-Tags,
Relationsmitglieder und der explizite Way→Relationsindex. Schema 28 verwendet
dieselbe Validierung und denselben Auswahlalgorithmus wie bisher. Je Gruppe
werden weiterhin Pfad-/Alternativmitgliedschaft, Auslässe, Relationsranking,
vollständige Routen, Publikationsveto, verbrauchte Ways und Namen neu berechnet.
Anonyme Routen verbrauchen ihre Ways weiterhin vor dem Publikationsveto.
Kanalorientierung, Geometrie, Routing und fachliche Klassifikation bleiben gleich.

Das optionale `reuse_metadata` ist standardmäßig `true`. Mit `false` wird die
bisherige vollständige Schema-28-Vorbereitung je Gruppe aufgerufen. Der Profiler
reicht diese Kontrolle über `--legacy-side-metadata-preparation` an den Child-
Prozess weiter und zeichnet `side_metadata_preparation` auf. Sie lässt sich mit
der Untergrund-Kontrolle kombinieren. Binary, Generator- und Cachefingerprints
sind innerhalb des Vergleichs identisch.

## Auswahl der Optimierung

Die [separate Diagnose](migration-proofs/native-side-network-diagnostic-20261020.json)
mit [archiviertem Instrumentierungspatch](migration-proofs/native-side-network-diagnostic-20261020.patch)
erfasst 32 Gewässer und 128 Pfadgruppen auf 16 Gewässern. Die aufsummierten
Auftragszeiten betragen 4,450 s für Metadatenauswahl und 4,480 s für
Kanalorientierung. Die unveränderten Metadatenindizes werden wiederholt aufgebaut
und bilden eine isolierbare Grenze. Deshalb wird diese Wiederholung zuerst
entfernt. Die instrumentierten Summen sind weder CPU-Zeit noch ein kontrollierter
Gesamtzeitvergleich; parallele Aufträge können sich überlappen.

## Kontrollierte reale Abnahme

Die [Rohmessungen](migration-proofs/native-side-metadata-comparison-20261020.json)
werden mit demselben Release-Binary und derselben gepinnten 32-Gewässer-Auswahl
aus `niedersachsen-261015.osm.pbf` erhoben. Zwei vollständige Vergleichspaare
verwenden die Reihenfolgen Kontrolle/vorbereitet und vorbereitet/Kontrolle.
Jede Variante erhält einen frischen Ausgabebestand und einen expliziten
inkrementellen Folgelauf; insgesamt acht Builds. Das erzwingt keinen kalten
Betriebssystem-Dateicache. Tests und Kompilierungen laufen außerhalb der Messung.

| Messgröße | Kontrolle | Vorbereitet | Änderung |
|---|---:|---:|---:|
| Gesamtzeit frisch (s) | 88.751 | 90.909 | +2.43 % |
| Native Modellbatches (s) | 35.091 | 36.586 | +4.26 % |
| Summe Seitennetz-Aufträge (s) | 13.791 | 11.967 | -13.23 % |
| Prozessbaum-RSS frisch (Byte) | 3,601,655,808 | 3,612,968,960 | +0.31 % |
| Gesamtzeit inkrementell (s) | 50.423 | 54.315 | +7.72 % |

Die lokale Seitennetzphase sinkt in beiden Vergleichspaaren. Ein zusätzlicher
Gesamtzeit- oder Speichergewinn ist damit **nicht belegt**: Gesamtzeit und native
Batchzeit liegen in diesem kleinen Vergleich höher. Auch unveränderte Phasen
und die inkrementellen Läufe schwanken. Die Ergebnisse werden vollständig
aufbewahrt; aus der Zielphaseneinsparung wird keine Gesamtbeschleunigung abgeleitet.

Alle acht Builds haben 1.056 bytegleiche öffentliche Dateien; die 32 Render-States
sind über alle Varianten identisch. Beide Varianten erreichen in jedem
inkrementellen Lauf 32 Cachetreffer. Alle 390 QA-Befunde einschließlich ihrer
Details entsprechen der unveränderten Abnahme. Es gibt keine RPC-Fehler,
Speicherschutz-Auslösungen oder verbliebenen gehaltenen Worker-Zustände.
Alle acht komprimierten Original-Traces sind per SHA-256 geprüft.


## Verifikation und Grenzen

Die [gesicherten Prüfnachweise](migration-proofs/native-side-metadata-validation-20261020.json)
belegen 89 Rust-Tests, 230 gezielte Python-Tests und 12.346 Tests der vollständigen
Python-Suite (396,33 s). Rustfmt, Clippy mit `-D warnings`, Release-Build und
der Installationstest eines nicht editierbaren Wheels sind erfolgreich.
Alle 470 getrackten Code-/Testdateien stimmen vor und nach der Messung mit dem
Implementierungscommit `9c6bf9485ee7f3758a660a0543853faa61fc2c5c` überein.

Die Integration vergleicht die vollständigen gehaltenen Modellzustände für
explizit deaktivierte, aktivierte und standardmäßige Wiederverwendung auf acht
Referenzfällen. Quellzustände bleiben unverändert; nach dem Löschen sind alle
gehaltenen Werte und Datensätze freigegeben. Rust-Tests prüfen getrennte Kontexte,
Namenswechsel, gerichtete Kanten, das anonyme Publikationsveto und ungültige
Indizes. Bestehende Referenztests decken Relationselektion, Fischpässe, große IDs,
Mehrportnetze und Kanalorientierung ab.

Die kleine regionale Auswahl belegt keine allgemeine Deutschland-Beschleunigung.
Phasensummen überlappender Aufträge sind keine Batch-Wandzeit. Abgetasteter
Prozessbaum-RSS kann geteilte Seiten mehrfach zählen. Inkrementelle Cachetreffer
führen den geänderten Seitennetzaufbau nicht aus; ihre Zeitschwankungen dürfen
dieser Optimierung nicht zugerechnet werden. Python bleibt Referenz/Fallback und
für geeignete Tests, Benchmarks und Netzwerk-/Verwaltungshelfer erhalten.
