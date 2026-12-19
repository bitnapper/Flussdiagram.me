# Begrenzte native Modellparallelität

Mit `--native-model-workers N` kann ein nativer Modell-Batch seine Flüsse auf
höchstens N Rust-Threads verteilen. Standard ist 1 (seriell); erlaubt sind 1–32.
Die regionale Python-Poolgröße bleibt bei `--jobs 1`. Die Veröffentlichung bleibt
seriell und verwendet die bisherigen Adapter.

```bash
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
python -m flussdiagramme.regional \
  --pbf-input niedersachsen.osm.pbf \
  --model-backend native --regional-backend native \
  --structural-qa-backend rust --jobs 1 \
  --native-model-batch-size 4 --native-model-workers 2 \
  --rust-command ./rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --wikidata-id Q1644 --wikidata-id Q701512 --wikidata-id Q89992007 \
  --layout-preset metro --output dist-native-parallel
```

**Ein neuer Rust-Build ist erforderlich.** Der neue Worker unterstützt weiterhin
den bisherigen seriellen Schema-85-Aufruf. Python lässt bei `workers=1` das neue
Protokollfeld weg. Parallelität benötigt Schema 86 mit `workers=2..32` und einen
aktuellen Worker; es gibt keine automatische Rückkehr zum seriellen Pfad.

Die Python-Regional-API verwendet `native_model_workers=N` zusätzlich zum
aktivierten `native_model_batch_size`. Der separate Modellexporter
`python -m flussdiagramme.native_batch` versteht ebenfalls
`--native-model-workers N`; sein `--batch-size` begrenzt weiterhin die Anzahl
zusammengehaltener Ergebnisse. Der Session-Aufruf heißt
`dataset_regional_model_batch(..., workers=N)`. Das Benchmarkskript gibt den
Schalter weiter und zeichnet ihn auf. Ungültige Threadzahlen und im Regionalbau
fehlender Batchmodus werden vor dem Regionsimport abgelehnt.

## Threads und Datenbesitz

Die regionale Quelle und ihr GEOS-Auswahlindex bleiben ausschließlich im
Anfragethread. Er materialisiert pro Welle höchstens N Flussdatensätze und
verschiebt diese in Modellthreads. Jeder Modellthread erzeugt einen eigenen
Store und eigene GEOS-/Geodäsieobjekte auf seinem Thread. Index, C-Kontexte und
Modellzustände werden nicht zwischen Threads geteilt. Es gibt keine neuen
unsicheren `Send`-/`Sync`-Implementierungen. Der vorhandene interne
Anfragepuffer ist threadlokal.

Innerhalb eines Batches werden höchstens N Threads bedarfsgesteuert gestartet
und über spätere Wellen auf demselben Platz wiederverwendet. Pro Fluss entstehen
ein frischer Store und eigene C-Kontexte. Eine Welle endet vollständig, bevor
die nächste beginnt. Alle Threads enden vor der Batchantwort. Ein kurzer Job
kann daher auf den längsten Job seiner Welle warten. Leere oder vollständig
abgelehnte Anfragen starten keine Threads. CPU- oder RAM-Ausstattung ändern
die konfigurierte Threadzahl nicht automatisch.
Details: [Threadwiederverwendung](native-model-thread-reuse.md).

Die Ergebnisse werden nach Abschluss der Welle in Eingabereihenfolge in den
Quell-Store übernommen. Doppelte Fluss-IDs mit unterschiedlichen Ergebnisnamen
bleiben zulässig. Cache-Treffer und zurückgestellte Flüsse werden weiterhin vor
Rust ausgesondert. Im Worker entsteht kein Python-Prozesspool und keine zweite
vollständige Region.

## Deterministisches Haltebudget

Vor jeder Welle wird das verbleibende geschätzte Haltebudget berechnet:
Gesamtbudget abzüglich Quelle, Regionalindex, fremder Handles und erfolgreicher
Ergebnisse früherer Wellen. Die geschätzten Größen der materialisierten
Flussdatensätze werden in Eingabereihenfolge reserviert. Passt ein Datensatz
nicht mehr hinein, erhält er einen Auswahlfehler; kleinere spätere Datensätze
können noch zugelassen werden. Ein leerer Datensatz reserviert mindestens ein
Byte. Auswahlfehler belegen keinen Anteil.

Das übrige Budget wird proportional zu diesen reservierten Größen verteilt.
Einzelne Rundungsbytes gehen in Eingabereihenfolge an zugelassene Plätze. Die
Summe der Platzbudgets ist exakt das Restbudget, sofern mindestens ein Platz
zugelassen wurde. Beispielsweise erhalten Datensätze mit 60 und 10 geschätzten
Bytes bei 100 verfügbaren Bytes die Anteile 86 und 14. Die vorherige gleichmäßige
Aufteilung hätte den großen Datensatz bereits bei der Auswahl abgelehnt.

Jeder private Store zählt Flussdatensatz, Modellzustände und Ergebnis gegen
seinen vor dem Jobstart festgelegten Anteil. Nach den Threads werden
Ergebnisse in Eingabereihenfolge in den Quell-Store verschoben. Zwischenzustände
und private Stores enden mit dem jeweiligen Thread. Die nächste Welle teilt das
dann freie Budget erneut auf. Metriken melden die Politik
`dataset_weighted_per_wave` und pro gestartetem Fluss zusätzlich
`dataset_estimated_bytes` neben `lane_limit_bytes`.

Die Aufteilung bleibt unabhängig von der zeitlichen Reihenfolge der Threads.
Datensatzgröße ist nur eine Heuristik für den Modellbedarf: Ein kleiner
Datensatz kann vergleichsweise viel Modellbudget benötigen. Daher kann ein
Fluss weiterhin parallel scheitern, obwohl er seriell passt; die Gewichtung ist
keine allgemeine Verbesserung jeder Lastverteilung. Ungenutztes Budget wird
nach Jobstart innerhalb derselben Welle nicht verliehen. Es gibt keine
Wiederholung, Threadzahlverringerung oder Budgeterhöhung. Weniger Threads,
kleinere Batches oder ein höheres `--native-cache-mib` bleiben Entscheidungen
des Aufrufers.

Das ist ein Budget für gehaltene JSON-Bytes und geschätzte Datensatz-/Indexbytes,
keine harte RSS-Grenze. Materialisierung, temporäre Rechenobjekte,
Konfigurations-/Übertragungsdaten, Python-Adapterdaten, Threadstacks und
Allocatorseiten können zusätzlichen Speicher belegen.

## Fehler und Laufzeiten

Modellfehler eines Flusses verhindern die Berechnung anderer Flüsse nicht.
Fehlerphase und Nachricht bleiben je Fluss abrufbar; Schlüssel werden vor allen
Berechnungen wie bisher auf Kollisionen geprüft. Ein Rust-Unwind im Modellthread
wird als Threadfehler gesammelt, nachdem seine lokalen Objekte abgebaut wurden.
Das ist keine Isolation gegen Prozessabbruch, OOM oder Fehler in nativen
Bibliotheken: Dann beendet die bestehende Session den gesamten Worker.

Der Timeout gilt für den gesamten Batch. Ein Timeout beendet den Rust-Prozess
samt Threads und Kindern, ohne Wiederholung oder Wiederaufnahme. Der
Regionalbericht verwendet weiterhin seine bisherigen fachlichen Fehlerfelder.
Caller-eigene Sessions und fremde Handles behalten ihren Besitzvertrag.

Schema 86 meldet `parallel.max_active_workers`, angeforderte Threads,
Wellenzahl und Budgetpolitik. Pro gestartetem Fluss enthält `parallel` die
Welle, den Platz, eine tatsächliche Rust-Thread-ID, das Platzbudget sowie
Start-/Endzeiten relativ zum Beginn der Anfrage. Die Phasenzeiten bleiben
separat. Der Regionalbau übernimmt diese Daten in die komprimierten Flussdetails,
außerhalb der aufsummierten Zeitfelder. Die kleine Metrikdatei enthält
angeforderte und maximal beobachtete aktive Modellthreads. Zeitanteile der
Regionalanfrage werden wie beim seriellen Batch als gemeinsame Aufrufdauer
verteilt; die Rust-Phasendauern liefern die individuell gemessene Rechenzeit.

Die Versionsprüfung des PROJ-Runtimes wird kurz prozessweit gesperrt: Die
[PROJ-9.8.1-Implementierung von `proj_info`](https://github.com/OSGeo/PROJ/blob/9.8.1/src/info.cpp)
füllt gemeinsame Informations- und Versionspuffer. Der Rust-Wrapper hält Aufruf
und Lesen dieser Pointer zusammen unter einem Mutex. Geodätische Berechnungen
verwenden weiterhin eigene Ellipsoide und laufen außerhalb dieser Sperre.
Ein erster Testlauf hatte ohne diese Absicherung sporadische Versionsfehler;
die Versionsprüfung wird weder übersprungen noch durch einen Retry verdeckt.

## Validierung und Grenzen

Die ursprüngliche Abnahme mit gleichmäßigen Anteilen umfasste 719 gezielte Python-/Integrationstests, 50 Rust-Tests, rustfmt
und Clippy mit `-D warnings`. Dazu gehören Modell-/Graph-Parität für alle
Referenzfixtures, vollständige Website-Ausgaben mit PBF/nativer Vorbereitung,
Cacheumschaltung, Fehler zwischen Erfolgen und in jeder Modellphase, feste
Budgetanteile, leere Anfragen, Grenzen der Threadzahl, Timeout und
Besitz fremder Handles. Ein zusätzlicher Stresstest berechnet 320 kurze Modelle
mit vier Threads und wiederholter PROJ-Versionsprüfung ohne Zustandsreste.
Die gesamte Python-Suite wurde nicht erneut ausgeführt.

Die Metrik `native_model_max_active_workers` zählt die tatsächlich beobachtete
Gleichzeitigkeit im Schema-86-Modelllauf. Im nicht instrumentierten seriellen
Schema-85-Pfad bleibt sie 0. Rust-Thread-IDs und Intervalle dienen dem
Parallelitätsnachweis und sind keine stabilen fachlichen Kennungen.

Der ursprüngliche reale Nachweis mit gleichmäßigen Anteilen und acht ausgewählten Niedersachsen-Flüssen, vollständiger
Website-Veröffentlichung, Batchgröße 4 und 1/2/2/1 Modellthreads liegt unter
`docs/migration-proofs/niedersachsen-native-model-parallel-20261017.json`.
Es ist keine Abnahme aller regionalen Gewässer oder eines Deutschland-Builds.
Adaptive Arbeitsverteilung, Wiederverwendung über Batchgrenzen und breitere
Ressourcen-/Skalierungsabnahmen bleiben offen. Mehr Threads werden nicht
standardmäßig eingeschaltet.

Die reale Prüfung verwendet dieselbe gepinnte Niedersachsen-PBF mit Leine,
Elbe, Ise, Ilmenau, Böhme, Oker, Innerste und Mühlengraben. Alle vier frischen
Website-Builds verwenden Metro, `jobs=1`, native Strukturprüfung, Batchgröße 4
und `native-cache-mib=6144`. Währenddessen liefen keine Tests oder anderen Builds.

| Rust-Modellthreads | CLI-Dauer | Gemessener Prozessbaum-Peak-RSS |
| --- | ---: | ---: |
| 1, Lauf 1 | 115,560 s | 3,525 GiB |
| 2, Lauf 1 | 104,665 s | 4,523 GiB |
| 2, Lauf 2 | 106,850 s | 4,523 GiB |
| 1, Lauf 2 | 112,717 s | 3,505 GiB |

Alle 608 öffentlichen Dateien sind in allen vier Läufen bytegleich, ebenso der
fachliche Bericht nach Entfernung ausschließlich von `slowest_phase`. Alle acht
Flüsse sind erfolgreich, ohne Cache-Treffer, fehlgeschlagene Batch-Anfragen,
Speicherschutzabbruch oder temporäre Artefaktreste. Nach Abschluss aller Läufe
sind die Dateien weiterhin unverändert und die beobachteten Rust-Prozesse beendet.

Jeder parallele Build erfasst maximal zwei gleichzeitig aktive Modellthreads,
vier überlappende Zweierwellen und acht unterschiedliche tatsächliche
Modellthread-IDs. Es bleibt ein Rust-Prozess mit einer regionalen Quelle. Die
607 Dateien des vorherigen Website-Nachweises sind weiterhin unverändert; die
zusätzliche Datei ist die zwischenzeitlich auf main ergänzte
`.well-known/security.txt`, die unverändert übernommen wurde.

Im Mittel 114,138 → 105,757 Sekunden (−7,3 %) bei +28,7 % gemessenem
Prozessbaum-Peak-RSS. Die Speicherwerte sind im Abstand von 50 ms gemessene
Summen residenter Seiten beobachteter Prozesse; geteilte Seiten können mehrfach
zählen. Die kleine Auswahl und zwei Läufe pro Modus belegen keine allgemeine
Skalierung. Der Standard bleibt ein Modellthread; höhere Parallelität ist eine
explizite Entscheidung mit zusätzlichem Speicherbedarf.


## Gewichtete Budgetverteilung

Die Folgeänderung ersetzt nur die Schema-86-Budgetpolitik; CLI, Standards,
Wellenanzahl und serielles Schema 85 bleiben erhalten. Ein aktueller Rust-Build
ist erforderlich. Vier zusätzliche Rust-Tests prüfen Größenverhältnisse,
Zulassung in Eingabereihenfolge, leere/Null-Budgets, Integergrenzen und sämtliche
Dreierkombinationen kleiner Datensatzgrößen unter 40 Budgetgrenzen. Ein neuer
Integrationstest verwendet zwei sehr unterschiedlich große Flussdatensätze:
Der große Datensatz übersteigt die vorherige halbe Budgetgrenze. Beide Modelle
müssen mit gewichteten Anteilen gelingen und dem seriellen Modell inhaltlich
entsprechen, in beiden Eingabereihenfolgen und bei wiederholten Aufrufen ohne
verbliebene Handles.

Die oben genannten Laufzeit-/RSS-Werte stammen vom vorherigen Worker und
belegen keine Beschleunigung oder Speicherersparnis durch die Gewichtung.

Aktuell bestehen 722 gezielte Python-/Integrationstests (721 im breiten Lauf,
ein zusätzlicher Zulassungs-/Besitztest), 54 Rust-Tests, rustfmt und Clippy mit
`-D warnings`. Der Zulassungstest prüft einen zu großen Datensatz vor einem
kleinen erfolgreichen Fluss, vollständige Budgetzuteilung an den kleinen Fluss
und unveränderte Store-Zähler nach wiederholten Aufrufen. Beide neuen
Größenverhältnis-Tests scheitern mit dem vorherigen Worker nachweislich an dessen
hälftigem Datensatzlimit und bestehen mit dem gewichteten Worker. Die gesamte
Python-Suite wurde nicht erneut ausgeführt.


Der neue reale Nachweis liegt unter
`docs/migration-proofs/niedersachsen-native-model-weighted-20261017.json`.
Zwei frische Website-Builds mit denselben acht Niedersachsen-Flüssen,
Batchgröße 4 und `native-cache-mib=6144` sind erfolgreich. Alle 608 öffentlichen
Dateien sind bytegleich zwischen seriell und gewichtet parallel sowie zum
vorherigen Nachweis. Der fachliche Bericht stimmt nach Entfernung ausschließlich
von `slowest_phase` überein. Es gibt keine Cache-Treffer, Anfragefehler,
Speicherschutzabbrüche, temporären Artefakte oder verbliebenen beobachteten
Rust-Prozesse. Vier Zweierwellen überlappen tatsächlich.

| Modellthreads / Budgetpolitik | CLI-Dauer | Prozessbaum-Peak-RSS |
| --- | ---: | ---: |
| 1 / seriell | 113,607 s | 3,506 GiB |
| 2 / datensatzgewichtet | 108,582 s | 4,461 GiB |

Dies ist je ein Lauf zur Ausgabe-/Ressourcenabnahme, kein Vergleich zur
vorherigen parallelen Budgetpolitik und kein belastbarer Geschwindigkeitsnachweis.
Die 50-ms-RSS-Summe kann geteilte Seiten mehrfach zählen. Während der Messung
liefen keine weiteren Tests oder Builds; Eingabe, Generator und Worker waren
gepinnt. Die Gewichtung wird dadurch für diese acht Flüsse bestätigt, nicht für
alle 12.117 Katalogeinträge oder Deutschland.


Die aktuelle Folgeänderung verwendet die gewichteten Anteile mit
[batchweise wiederverwendeten Threads](native-model-thread-reuse.md).
Die historischen Nachweise oben mit acht unterschiedlichen Modellthread-IDs
beziehen sich auf den vorherigen Worker mit einem neuen Thread pro Fluss.
