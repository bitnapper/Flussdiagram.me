# Rust-Modellthreads innerhalb eines Batches wiederverwenden

Schema 86 startet jetzt höchstens N Modellthreads pro Batch und verwendet jeden
Wellenplatz in späteren Wellen auf demselben Thread weiter. Zuvor entstand pro
zugelassenem Fluss ein neuer Thread. Neun Jobs benötigen bei zwei Threads somit
zwei statt neun Threadstarts. Die Wiederverwendung endet an der Batchgrenze;
sämtliche Threads werden vor der Antwort beendet und verbunden.

## Verwendung

Ein neuer Worker-Build ist erforderlich:

```bash
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Die bestehende Aktivierung bleibt `--native-model-batch-size 4
--native-model-workers 2 --jobs 1` mit nativem Modell-/Regionalbackend. Es gibt
keinen neuen Schalter. Der Standard bleibt ein Modellthread. Serielles Schema
85 und das bisherige Paket bei `workers=1` bleiben unverändert. Aufruf und
Budgets: [Native Modellparallelität](native-model-parallel.md).

## Datenbesitz und Beendigung

Jeder Platz startet seinen Thread erst beim ersten zugelassenen Job. Leere
Anfragen und vollständig wegen des Datensatzbudgets abgelehnte Anfragen starten
keine Threads. Ein zunächst abgelehnter Platz kann in einer späteren Welle
seinen ersten Thread starten.

Pro Platz gibt es einen Eingabekanal ohne Warteschlange und einen Ergebniskanal
mit genau einem Pufferplatz. Höchstens ein Job ist pro Platz offen. Der Puffer
ermöglicht eine Ergebnisabgabe auch dann, wenn der Anfragethread noch anderen
Plätzen Arbeit übergibt oder gerade die Kanäle schließt.

Jeder Job erzeugt einen frischen privaten Store und eigene GEOS-/Geodäsieobjekte
auf seinem Modellthread. Diese Objekte und Zwischenzustände enden vor der
Jobantwort. Nur eigene OSM-Teildatensätze und JSON gehen durch die Kanäle.
Quelle, Auswahlindex und C-Kontexte bleiben auf ihren Threads. Es gibt keine
neuen unsicheren Send-/Sync-Implementierungen. Ein Drop-Guard gibt den internen
threadlokalen Anfragepuffer auch bei einem Rust-Unwind frei.

Die Wellenbarriere bleibt: Auswahl und Zulassung, feste datensatzgewichtete
Budgets, Modellberechnung aller zugelassenen Plätze, vollständige Ergebnisannahme,
geordnete Übernahme in den Quell-Store, erst danach die nächste Welle. Ein früher
fertiger Thread wartet ohne privaten Modellzustand. Es gibt keinen adaptiven
Arbeitsverteiler oder Budgetausleihe. Datensatzgewicht bleibt eine Heuristik;
das geschätzte Haltebudget ist keine harte RSS-Grenze.

Ein zweiter Drop-Guard schließt vor dem Join den Eingabekanal und verbindet den
Thread auch bei früher Rückkehr oder Unwind im Anfragethread. Der eine
Ergebnispuffer verhindert dabei eine Blockade an einer ungelesenen Antwort.
Private Stores und C-Kontexte werden nicht über Jobs hinweg gehalten; Threads
werden nicht über Batchgrenzen hinweg gehalten.

## Fehler und Metriken

Ein abgefangener Modell-Unwind wird zum Fehler dieses Flusses. Nach Freigabe
seiner lokalen Objekte kann der Thread den nächsten Job desselben Platzes
bearbeiten. Bricht ein Thread außerhalb dieser Fehlergrenze unerwartet ab,
trennt sich sein Kanal: Der aktuelle und spätere Jobs dieses Platzes erhalten
Workerfehler; innerhalb dieses Batches wird der Platz nicht neu gestartet.
Threadstartfehler werden ebenfalls nicht wiederholt. Andere Plätze laufen
weiter. Es gibt keinen Job-Retry oder seriellen Fallback. Timeout und
Prozessabbruch beenden weiterhin den gesamten Worker; native Speicherfehler
sind keine isolierten Rust-Unwinds.

Schema 86 ergänzt `parallel.thread_policy = "reuse_per_batch"` und
`parallel.threads_started`. Pro Fluss bleiben Welle, Platz, tatsächliche
Thread-ID, Budget und Zeiten erhalten. Ein Platz behält innerhalb seines
Batches dieselbe ID; IDs sind keine stabilen fachlichen Kennungen.

Website-Metriken und der eigenständige Modellexporter summieren die Threadstarts
über ihre Batchanfragen als `native_model_threads_started`.
`native_model_max_active_workers` zählt weiterhin beobachtete Gleichzeitigkeit.
Im seriellen Pfad oder mit einem älteren Worker ohne Startzähler bleibt der
neue Zähler 0. Die Summe zählt empfangene Batchantworten; bei einem
Anfrageabbruch kann sie unvollständig sein. Cache-Treffer starten keine Modellthreads.

## Prüfstand

Die Tests umfassen Modell-/Graph-Parität sämtlicher Referenzfixtures,
Wiederverwendung mit zwei/vier Threads, Fehler zwischen erfolgreichen Jobs,
Wellenbarrieren, drei getrennte Anfragen ohne Zustandsreste, verspätete erste
Platzbelegung und vollständige Auswahlablehnung ohne Threadstart. Website-,
PBF-, Cache-, Eigentümer- und Timeout-Prüfungen bleiben enthalten.

Rust-Tests prüfen zusätzlich einen abgefangenen Job-Panic und den folgenden Job
auf demselben Thread, Eltern-Unwind mit ungelesenem Ergebnis, Join eines
unerwartet abgebrochenen Threads und die Freigabe des Anfragepuffers bei Unwind
und normalem Dispatchfehler. Die Gesamt-Python-Suite ist nicht Teil dieser
gezielten Prüfung. Aus Threadwiederverwendung allein folgt keine belastbare
allgemeine Beschleunigung oder Skalierung.


Nach Wiederherstellung der Arbeitsumgebung bestehen 725 gezielte Python-/
Integrationstests und 59 Rust-Tests, rustfmt sowie Clippy mit `--all-targets
-D warnings`. Die Abnahmeumgebung verwendet Rust 1.99.1,
NetworkX 3.7, Shapely 2.2.0 und PyProj 3.8.0 mit PROJ 9.8.1. Die gezielten
Prüfungen wurden in dieser Umgebung erneut ausgeführt. Die beiden früher beobachteten
Gegenproben mit dem alten Worker (neun Thread-IDs bei neun Jobs statt zwei/vier)
stehen im Nachweis als Diagnose vor der Unterbrechung; der alte Worker wurde
in der neuen Umgebung nicht erneut gebaut.


## Reale Abnahme

Zwei frische Website-Builds mit acht ausgewählten Niedersachsen-Flüssen,
Batchgröße 4, `jobs=1`, nativer Strukturprüfung und `native-cache-mib=6144`
bestehen. Die gepinnte PBF wurde nach der Unterbrechung erneut geladen und
anhand ihres SHA-256-Hashes bestätigt. Während der Messung liefen keine anderen
Builds oder Tests; Generator und Worker blieben unverändert.

| Modellthreads | CLI-Dauer | Prozessbaum-Peak-RSS | Modellthreadstarts |
| --- | ---: | ---: | ---: |
| 1 / seriell | 111,804 s | 3,507 GiB | 0 |
| 2 / Wiederverwendung im Batch | 104,478 s | 4,522 GiB | 4 |

Alle acht Flüsse sind erfolgreich, ohne Cache-Treffer, Anfragefehler oder
Speicherschutzabbruch. Alle 608 öffentlichen Dateien sind zwischen beiden
Läufen und zum vorherigen Nachweis bytegleich. Fachliche Berichte stimmen
nach Entfernung ausschließlich von `slowest_phase` überein. Dateien wurden
nach Abschluss erneut gehasht; keine temporären Artefakte oder verbliebenen
beobachteten Worker-Prozesse wurden gefunden.

Jeder der zwei Modell-Batches verwendet zwei tatsächliche Thread-IDs über
beide Wellen hinweg; insgesamt vier Threads statt acht im vorherigen
parallelen Nachweis. Zwischen Batches sind die IDs verschieden. Alle vier
Zweierwellen überlappen tatsächlich, zwischen den Wellen desselben Batches
gilt die vollständige Barriere. Es bleibt ein Rust-Prozess mit einer Region.

Je ein Lauf pro Modus belegt keine allgemeine Beschleunigung und isoliert
keinen Laufzeitgewinn durch Threadwiederverwendung gegenüber dem vorherigen
parallelen Worker. Die RSS-Summe wird alle 50 ms erfasst und kann geteilte
Seiten mehrfach zählen. Das ist eine Abnahme für acht Flüsse, nicht für alle
12.117 Katalogeinträge oder Deutschland. Der Standard bleibt seriell.

Rohdaten, Dateihashes, Threadintervalle, Budgets, Runtime-/Quell-/Workerhashes
und Sampler:
`docs/migration-proofs/niedersachsen-native-model-thread-reuse-20261017.json`.
