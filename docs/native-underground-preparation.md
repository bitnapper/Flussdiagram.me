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
Gewässern und zwei vollständige Vergleiche in entgegengesetzter Reihenfolge:
Kontrolle/Standard und Standard/Kontrolle. Jede Variante erzeugt einen neuen
Ausgabeordner und führt danach einen expliziten inkrementellen Build aus.
Beide Varianten verwenden denselben finalen Worker
(`ee3c464cca2856dde62857e8c939318e8c611c9a132ba75de5415babb78c0ee9`),
dieselben Paket-/Profilerquellen, Backend-Kennungen und Parameter. Ein kalter
Betriebssystem-Dateicache wird nicht erzwungen. Auswertung und Quellenprüfungen
des Elternprozesses liegen außerhalb der gemessenen CLI-Zeit.

Der [Vergleichsbericht](migration-proofs/native-underground-comparison-20261020.json)
enthält acht dauerhaft gesicherte Builds mit verlustlosen, SHA-geprüften RPC-Traces.
Die [Abnahmeprüfungen](migration-proofs/native-underground-validation-20261020.json)
halten den beobachteten Teststand und die erneut geprüften Traces fest. Alle 469
verfolgten Code-/Testdateien entsprechen unverändert dem getesteten
Implementierungscommit `e4f9dd5f9478a73bb961fac89b3897e6e789addd`.

| Frischer Build, CLI-Sekunden | Kontrolle | Vorbereitung je Gewässer | Kürzer |
| --- | ---: | ---: | ---: |
| Vergleich 1, Kontrolle zuerst | 91,41 | 85,61 | 6,3 % |
| Vergleich 2, Vorbereitung zuerst | 94,63 | 84,38 | 10,8 % |

| Median der zwei frischen Läufe | Kontrolle | Vorbereitung je Gewässer | Differenz aus Medianen |
| --- | ---: | ---: | ---: |
| CLI-Zeit, Sekunden | 93,02 | 85,00 | −8,6 % |
| Native Modellbatches, Wandzeit in Sekunden | 41,96 | 34,22 | −18,4 % |
| `branches`, aufsummierte Auftragssekunden | 20,19 | 9,32 | −53,8 % |
| Abgetasteter Prozessbaum-RSS, MiB | 3.434,64 | 3.435,49 | praktisch unverändert |

Der frische Build ist in beiden Vergleichen schneller. Die Aussage gilt für
diese Auswahl mit zwei nativen Workern und Batchgröße vier. Die aufsummierten
Auftragszeiten überlappen und sind keine CPU-Zeit. Der abgetastete Prozessbaum-RSS
kann geteilte Seiten mehrfach zählen; ein Gesamt-RAM-Gewinn ist hier nicht belegt.

Die inkrementellen Mediane betragen 49,96 beziehungsweise 49,74 Sekunden. Alle
vier Cache-Läufe verwenden 32 Gewässer wieder und führen keine nativen
Modellphasen aus; ihre Zeitdifferenz wird dieser Änderung nicht zugerechnet.
Alle acht Builds liefern dieselben 1.056 öffentlichen Dateien, auch gegenüber
der vorherigen Abnahme. Die vier abschließenden Ausgabeordner wurden auf dieselben
32 Cache-States, Gewässerstatus und 390 QA-Findings geprüft. Alle Worker sind
beendet und die gehaltenen Bestände vor Manifest und Shutdown freigegeben.
Keine fehlgeschlagenen Gewässer, RPC-Fehler oder Speicherwächter-Auslösungen.

Ein dritter Vergleich wurde im ursprünglichen Lauf ebenfalls abgeschlossen und
geprüft. Seine Rohmessdateien waren beim Zurücksetzen der Arbeitsumgebung noch
nicht in Git gesichert. Er ist aus dieser Abnahme und allen Kennzahlen ausgeschlossen.
Die acht gesicherten Traces wurden nach Wiederherstellung erneut geprüft; die
oben genannten Tests beziehen sich auf den unveränderten Implementierungscommit.

## Nächste gemessene Grenze

Nach der Änderung ist `side_networks` mit 12,74 aufsummierten Auftragssekunden im
Median die größte Modellphase; es folgen `features` mit 10,53 und `branches` mit
9,32 Sekunden. Als nächstes folgt die genauere Untersuchung der Seitennetze.
Benchmark-, Netzwerk-/Wikidata- und geeignete Verwaltungshelfer bleiben Python.

