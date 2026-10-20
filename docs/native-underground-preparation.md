# Untergrundtopologie einmal je Modellaufbau vorbereiten

## Gemessene Grenze

Die [Phasenmessung](native-model-phase-profile.md) zeigte `branches` als größte
aufsummierte native Modellphase. Der anschließende
[Diagnoselauf](migration-proofs/native-branches-diagnostic-20261020.json) teilt
den bisherigen Astaufbau auf: 9,47 von 19,24 Sekunden aufsummierter Rechenzeit
entfallen auf Untergrundabschnitte der Seitenäste; die Zustandsübernahme samt
Speicherabrechnung benötigt nur 0,0076 Sekunden. Seiteneigenschaften benötigen
weitere 5,28 Sekunden. Diese verstrichenen Auftragszeiten überlappen bei zwei
Workern und sind weder Batch-Wandzeit noch CPU-Zeit.

Die Diagnose verwendet den vorherigen Code mit einem separat gebauten,
instrumentierten Worker. Der [vollständige Patch](migration-proofs/native-branches-diagnostic-20261020.patch),
Binärhash, Aufruf, sämtliche 64 Messzeilen und verlustlos gepackte RPC-Trace stehen
in der Abnahme. Die instrumentierte Gesamtlaufzeit ist kein Performancevergleich.
Die Diagnose erzeugt dieselben 1.056 öffentlichen Dateien wie die vorherige
Abnahme. Die Instrumentierung ist nicht Teil des produktiven Workers.

## Änderung und Vertrag

`underground_runs::Prepared` erstellt je nativem Astaufbau einen unveränderlichen
Index aus dem gehaltenen Datensatz und Graphen: Untergrundklassifikation je Way
und Kanten mit Länge und zugehörigen Way-IDs. Alle Seitenast- und Hauptlaufabfragen
verwenden diesen Index. Wiederholtes Aufbauen vollständiger Way-/Kanten-JSON-Listen
sowie deren wiederholtes Dekodieren und Indizieren entfallen in diesem Pfad.

Die bestehende Klassifikation einschließlich Unicode-Leerzeichen und Vorrang von
`tunnel=culvert`, Abschnittsbildung, Mindestlänge und Projektion bleiben gemeinsam
mit dem herkömmlichen Schema-30-Pfad implementiert. Ausgewählte Ways, Pfad,
Anschlussrollen und Kilometer bleiben je Abfrage individuell. Der Index wird
nicht zwischen Gewässern, Datensatzrevisionen oder Aufträgen geteilt und erzeugt
keinen gehaltenen Worker-Handle. Lokale Freigabe erfolgt auch bei Fehlern.

Schema 80 akzeptiert optional `reuse_underground`; Standard ist `true`. `false`
verwendet die vorherige Aufbereitung je Abfrage und dient als ausdrückliche
Messkontrolle. Die normalen Python- und CLI-Aufträge müssen keine neue Option
senden. Der externe Schema-30-Aufruf behält seinen bisherigen Eingabevertrag.
Er verwendet dieselbe Klassifikations-/Abschnittslogik, baut seinen Kontext aber
je Aufruf. Python-Referenz und Compare bleiben erhalten.

`scripts/profile-native-core.py --legacy-underground-preparation` setzt nur im
Messkindprozess `branches.reuse_underground=false`. Der Bericht kennzeichnet
`underground_preparation` als `per-query` beziehungsweise `per-river`. Dadurch
verwenden Kontrolle und Standard dieselbe finale Binärdatei, Paketquellen,
Cache-Kennungen und übrigen Optionen.

## Abnahme

Geprüft mit 12.335 Python-Tests (360,85 s), 87 Rust-Tests, `cargo fmt --check`,
Clippy für alle Targets mit `-D warnings` sowie installiertem Wheel außerhalb
des Repositories. Die 297 gezielten Tests bestehen ebenfalls. Acht eingefrorene
Datensätze vergleichen Aufbereitung je Abfrage, explizite Wiederverwendung und
Standard im selben Worker, einschließlich unveränderter Quellzustände und
Freigabe. Rust-Tests prüfen wechselnde Way-Auswahl, Projektion, getrennte Kontexte
mit gleichen IDs sowie ungültige Kontext-/Topologieabfragen. Die bisherigen
unabhängigen Python-Referenzprüfungen bleiben Teil der Abnahme.

Die reale Messung verwendet dieselbe gepinnte Niedersachsen-Auswahl mit 32
Gewässern und drei Vergleiche in der Reihenfolge Kontrolle/Standard,
Standard/Kontrolle, Kontrolle/Standard. Jede Variante erzeugt einen neuen
Ausgabeordner und führt danach einen expliziten inkrementellen Build aus.
Beide Varianten verwenden denselben finalen Worker
(`ee3c464cca2856dde62857e8c939318e8c611c9a132ba75de5415babb78c0ee9`),
dieselben Paket-/Profilerquellen, Backend-Kennungen und Parameter. Ein kalter
Betriebssystem-Dateicache wird nicht erzwungen. Auswertung und Quellenprüfungen
des Elternprozesses liegen außerhalb der gemessenen CLI-Zeit.

Die Ergebnisse des kontrollierten Vergleichs werden nach Abschluss ergänzt.
Eine allgemeine Beschleunigung oder RAM-Einsparung wird daraus nicht vorab
abgeleitet.
