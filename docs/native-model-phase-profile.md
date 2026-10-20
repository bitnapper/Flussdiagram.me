# Native Modellphasen dauerhaft profilieren

## Anlass und Messvertrag

Nach Schema 124–126 ist die vollständige Python-Modellübergabe im vorbereiteten
nativen Veröffentlichungspfad entfallen. Der anschließende Einzelvergleich
belegte keinen zusätzlichen Laufzeitgewinn; die größte Zeitabweichung lag im
unveränderten nativen Modellbatch. Deshalb wird zuerst dessen Aufteilung gemessen.

Rust liefert bereits `phase_seconds` je Batchauftrag. Die Werte stehen in
`build-metrics-details.json.gz`, wurden bisher aber nicht in den dauerhaften
Bericht von `scripts/profile-native-core.py` übernommen. Der inkrementelle
Folgelauf ersetzt die Detaildatei im gemeinsamen Ausgabeordner. Der Profilbericht
sichert jetzt vor jedem Folgelauf unter `runs[].native_model_phases`:

* sämtliche gemessenen Aufträge mit Gewässer-ID, Status, Batchnummer und originalen
  Phasenwerten, einschließlich unvollständiger Fehlerfälle;
* je Phase Anzahl, Summe, Median, Maximum und ID des langsamsten Gewässers;
* eine deterministische Rangfolge nach aufsummierter Zeit und Phasenname.

Es werden alle Detailzeilen verwendet, unabhängig von den höchstens 100 Fällen
im kompakten Buildbericht. Unbekannte Phasennamen bleiben erhalten. Fehlende
Phasen sind ungemessen und werden nicht als Null ergänzt. Ungültige, negative
oder nicht endliche Zeiten lassen den Profillauf fehlschlagen.

Die Werte sind verstrichene Zeiten je Auftrag. Native Worker können überlappen;
ihre Summe ist weder Batch-Wandzeit noch CPU-Zeit. Die tatsächliche Batch-Wandzeit
steht weiterhin separat unter `metrics.native_model_batch_seconds`. Die
Stufenmessung umfasst den vorhandenen gesamten Stufenaufruf einschließlich
Zustandsaktualisierung und Speicherabrechnung. Sie trennt diese internen Anteile
nicht auf und ersetzt keinen nativen CPU-Profiler.

Die Auswertung erfolgt im Elternprozess nach Ende des gemessenen Builds. Weder
Rust-Berechnung noch produktive Python-Paketdateien werden für diese Messung
geändert.

## Prüfung

Die 32 Profiler-Tests prüfen unter anderem den Fall jenseits der Top 100,
Teilfehlermessungen, zusätzliche Phasennamen, Gleichstände und ungültige Zeiten.
Ein echter PBF-Fixturelauf prüft frische Ausgabe, Cache-Wiederverwendung und einen
separaten Python-Profillauf mit Rust-Worker und osmium. Der zusätzliche Profillauf
geht weiterhin nicht in die Zeitmediane ein.

## Reale Messung

Der [Messbericht](migration-proofs/native-model-phases-20261020.json) verwendet
den unveränderten Rust-Worker der Schema-124–126-Abnahme
(`c4056ec574d31918030b9048c2515456b05ea830e1e17d38717d65bd08433e7b`),
den gepinnten Niedersachsen-PBF vom 15. Oktober 2026 (508.022.013 Byte) und dieselbe
[32-Gewässer-Auswahl](migration-proofs/native-core-selection-20261019.json).
Es laufen zwei native Worker bei Batchgröße vier, mit frischem Ausgabeordner je
Paar und explizitem inkrementellem Folgelauf. Ein kalter Betriebssystem-Dateicache
wird nicht erzwungen.

Die drei frischen Läufe bestätigen dieselbe Rangfolge:

| Messgröße in Sekunden | Lauf 1 | Lauf 2 | Lauf 3 |
| --- | ---: | ---: | ---: |
| Gesamter CLI-Build | 89,46 | 88,44 | 88,14 |
| Native Modellbatches, tatsächliche Wandzeit | 40,92 | 39,34 | 39,15 |
| `branches`, Summe der Auftragszeiten | 20,13 | 19,41 | 18,69 |
| `side_networks`, Summe der Auftragszeiten | 12,35 | 12,07 | 12,42 |
| `features`, Summe der Auftragszeiten | 9,96 | 9,51 | 9,06 |
| `start`, Summe der Auftragszeiten | 6,20 | 5,43 | 5,73 |
| `transfers`, Summe der Auftragszeiten | 3,76 | 3,90 | 3,80 |

Die Leine (`Q161051`) ist in allen drei Läufen der langsamste Auftrag für
`branches`, `side_networks` und `features`. Die vollständigen 13 Phasen und alle
32 Aufträge stehen je frischem Lauf im Messbericht. Die Wiederholungen untersuchen
dieselbe Implementierung; sie sind kein Vorher-/Nachher-Vergleich und belegen
keine neue Beschleunigung. Die Auswahl ersetzt keine vollständige Deutschland-
Abnahme.

Die inkrementellen Läufe benötigen 45,09 / 46,96 / 47,51 Sekunden und verwenden
jeweils alle 32 Gewässer wieder; sie enthalten keine nativen Modellphasen.
Der Median beträgt frisch 88,44 und inkrementell 46,96 Sekunden.
Alle sechs Builds erzeugen dieselben 1.056 öffentlichen Dateien, auch gegenüber
der letzten Schema-124–126-Abnahme. Die drei abschließenden Ausgabeordner haben
32 identische Cache-States, identische Gewässerstatus und 390 identische
QA-Findings. Kein Auftrag schlägt fehl; alle Worker sind beendet und die gehaltenen
Bestände vor Manifest und Shutdown vollständig freigegeben. Die verlustlosen
RPC-Traces sind SHA-geprüft; keine RPC-Fehler oder Speicherwächter-Auslösungen.
Die [Abnahmeprüfungen](migration-proofs/native-model-phases-validation-20261020.json)
halten diese Kontrollen und die tatsächlich ausgeführten Tests fest.

## Nächste Optimierungsgrenze

Zuerst `model_branches::build` näher aufteilen: eigentliche Berechnung,
Untergrundabschnitte, direkte Äste, Seiteneigenschaften sowie Zustandsübernahme
und Speicherabrechnung getrennt messen. Danach den nachgewiesenen größten Anteil
optimieren, mit Leine und den übrigen großen Fällen als gezielten Prüfaufträgen.

Ein konkreter Codekandidat ist `model_underground::runs`: Der Astaufbau ruft ihn
für mehrere Seitenäste und den Hauptlauf auf; dabei werden Way-/Graphlisten neu
aufbereitet. Eine je Gewässer wiederverwendete native Vorbereitung wäre eine
mögliche Optimierung. Diese Beobachtung aus dem Code ist noch kein Nachweis,
welcher Anteil der `branches`-Zeit darauf entfällt. Fachliche Reihenfolgen,
Untergrundklassifikation, QA und Ausgabe müssen dabei unverändert bleiben.

`side_networks` und `features` folgen in dieser Reihenfolge. Netzwerk-/Wikidata-,
Benchmark- und geeignete Verwaltungshelfer bleiben Python. Ihr pauschaler
Sprachwechsel adressiert die hier gemessene native Modellzeit nicht.

Die anschließende Diagnose grenzt 9,47 Sekunden auf die Untergrundabschnitte der
Seitenäste ein; Zustandsübernahme und Speicherabrechnung sind mit 0,0076 Sekunden
kein maßgeblicher Anteil. Umsetzung und kontrollierter Vergleich der einmal je
Gewässer vorbereiteten Topologie stehen unter
[Native Untergrundvorbereitung](native-underground-preparation.md).
