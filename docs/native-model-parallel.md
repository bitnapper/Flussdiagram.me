# Begrenzte native Modellparallelität

Mit `--native-model-workers N` kann ein nativer Modell-Batch seine Flüsse auf
höchstens N Rust-Threads verteilen. Standard ist 1 (seriell); erlaubt sind 1–32.
Die regionale Python-Poolgröße bleibt bei `--jobs 1`. Die Veröffentlichung bleibt
seriell und verwendet die bisherigen Adapter.

```bash
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
python -m riverfahrplan.regional \
  --pbf-input niedersachsen.osm.pbf \
  --model-backend native --regional-backend native \
  --structural-qa-backend rust --jobs 1 \
  --native-model-batch-size 4 --native-model-workers 2 \
  --rust-command ./rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --wikidata-id Q1644 --wikidata-id Q701512 --wikidata-id Q89992007 \
  --layout-preset metro --output dist-native-parallel
```

**Ein neuer Rust-Build ist erforderlich.** Der neue Worker unterstützt weiterhin
den bisherigen seriellen Schema-85-Aufruf. Python lässt bei `workers=1` das neue
Protokollfeld weg. Parallelität benötigt Schema 86 mit `workers=2..32` und einen
aktuellen Worker; es gibt keine automatische Rückkehr zum seriellen Pfad.

Die Python-Regional-API verwendet `native_model_workers=N` zusätzlich zum
aktivierten `native_model_batch_size`. Der separate Modellexporter
`python -m riverfahrplan.native_batch` versteht ebenfalls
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

Je Welle werden höchstens N Threads gestartet und vollständig verbunden,
bevor die nächste Welle beginnt. Es handelt sich um begrenzte Wellen, nicht um
einen persistenten Threadpool oder einen adaptiven Arbeitsverteiler. Ein kurzer
Job kann daher auf den längsten Job seiner Welle warten. Mit weniger offenen
Flüssen als konfigurierten Threads werden nur die vorhandenen Flüsse gestartet.
Die Konfiguration richtet sich nicht automatisch nach CPU- oder RAM-Ausstattung.

Die Ergebnisse werden nach Abschluss der Welle in Eingabereihenfolge in den
Quell-Store übernommen. Doppelte Fluss-IDs mit unterschiedlichen Ergebnisnamen
bleiben zulässig. Cache-Treffer und zurückgestellte Flüsse werden weiterhin vor
Rust ausgesondert. Im Worker entsteht kein Python-Prozesspool und keine zweite
vollständige Region.

## Deterministisches Haltebudget

Vor jeder Welle wird das verbleibende geschätzte Haltebudget berechnet:
Gesamtbudget abzüglich Quelle, Regionalindex, fremder Handles und erfolgreicher
Ergebnisse früherer Wellen. Dieses Restbudget wird gleichmäßig auf die Plätze
**dieser** Welle verteilt; einzelne Restbytes gehen in Eingabereihenfolge an die
ersten Plätze. Die Summe der Platzbudgets überschreitet das Restbudget nicht.

Jeder private Store zählt Flussdatensatz, Modellzustände und Ergebnis gegen
seinen festen Anteil. Zu große Datensätze werden nach der Materialisierung vor
dem Threadstart abgelehnt. Nach den Threads werden erfolgreiche Ergebnisse
unter dem bereits geprüften gemeinsamen Budget in den Quell-Store verschoben.
Zwischenzustände und private Stores enden mit dem jeweiligen Thread. Die nächste
Welle teilt das dann noch freie Budget erneut auf.

Diese Politik macht Budgetfehler unabhängig von der zeitlichen Reihenfolge der
Threads. Ungenutztes Budget eines fehlgeschlagenen oder früh fertigen Platzes
wird innerhalb derselben Welle nicht verliehen. Deshalb kann ein Fluss parallel
am kleineren Anteil scheitern, obwohl er seriell in das Gesamtbudget passt.
Es gibt keine automatische Wiederholung, Threadzahlverringerung oder
Budgeterhöhung. Weniger Threads, kleinere Batches oder ein passend höheres
`--native-cache-mib` sind explizite Entscheidungen des Aufrufers.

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

Lokal bestehen 719 gezielte Python-/Integrationstests, 50 Rust-Tests, rustfmt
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

Der reale Nachweis mit acht ausgewählten Niedersachsen-Flüssen, vollständiger
Website-Veröffentlichung, Batchgröße 4 und 1/2/2/1 Modellthreads liegt unter
`docs/migration-proofs/niedersachsen-native-model-parallel-20261017.json`.
Es ist keine Abnahme aller regionalen Gewässer oder eines Deutschland-Builds.
Adaptive Arbeitsverteilung, Wiederverwendung der Modellthreads und breitere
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
