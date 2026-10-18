# Gebietsabfragen pro Fluss bündeln

Der native Gebietsadapter kann Hauptpfad- und Zweigpunktabfragen zusammen an
den gehaltenen GEOS-Index senden. `area_query_batch` (Schema 104) überträgt
höchstens 1.024 geordnete Schema-102-Point-/Intersect-Anfragen. Ergebnisse
stehen in derselben Reihenfolge; größere Flüsse werden in mehrere Pakete
geteilt. Ein leeres Paket liefert eine leere Liste. Index-Modus und Pakete
mit mehr als 1.024 Anfragen werden abgewiesen.

Der vorhandene GEOS-Kontextthread führt die Abfragen nacheinander aus, ohne
weitere Prozesse, Kontexte oder Threads. Polygonregeln und Sortierung nutzen
dieselbe Query-Funktion wie Einzelabfragen. Ein Fehler liefert kein teilweises
Paketergebnis; der Index bleibt verwendbar und seine Buchung unverändert.

`NativeAreaIndex.intersect_and_points()` prüft Hülle, Indexschlüssel und
Ergebniszahl und verwendet für jedes Ergebnis dieselbe Metadaten-/Identitäts-
und Reihenfolgeprüfung wie zuvor. Öffentliche Gebietsobjekte, Feldreihenfolge
und Metadatenänderungen bleiben erhalten. Compare prüft zusätzlich gegen die
Python-Geometriereferenz. Freie Schema-44-Aufrufe und Python-Indizes behalten
ihre Einzelabfragen; Schema 102 bleibt für gehaltene Indizes verfügbar.

Die Schema-99/100-Dateianreicherung verwendet die neue Methode, wenn der Index
sie anbietet. Alle Pakete müssen erfolgreich validiert sein, bevor eine
Stagingdatei entsteht. Auch ein Fehler im zweiten Paket veröffentlicht daher
keine teilweise angereicherte Datei. Hashbindung und blockweise Dateikontrolle
bleiben erhalten. Dateiansicht, Koordinatenbildung und Dateisteuerung bleiben
in Python. Früher Indexaufbau und Budgetreservierung aus #478 bleiben erhalten.
Die Paketgrenze ist keine harte RSS-Grenze für die einzelnen Ergebnisse.

Worker für Schema 104 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds derselben gepinnten Niedersachsen-PBF verwenden denselben
aktuellen Quellstand und dasselbe neue Release-Binary: Elbe, Oker, Mühlengraben,
Ise, Ilmenau, Böhme, Innerste und Leine; Batchgröße vier, zwei Modellworker,
ein Buildjob und 6.144 MiB logisches Cachebudget. Die Referenz ersetzt allein
`intersect_and_points` durch die bisherigen Einzelmethoden. Der zweite Lauf
verwendet die neue Standardmethode. Während beider Läufe laufen keine Tests
oder Compiler. Der frühe Schema-103-Indexaufbau aus #478 bleibt in beiden aktiv.

| Messgröße | Einzelabfragen | Gebündelte Abfragen |
| --- | ---: | ---: |
| Geometrische Einzelprüfungen | 757 | 757 |
| Query-RPCs | 757 | 8 |
| Datei-RPCs (99/100) | 16 | 16 |
| Indexerstellung und Drop | 2 | 2 |
| Gebiets-RPCs einschließlich Dateien | 775 | 26 |
| Anfrageframes | 762.627 Byte | 657.850 Byte |
| Antwortframes | 849.435 Byte | 760.848 Byte |
| Gebietsverkehr beider Richtungen | 1.612.062 Byte | 1.418.698 Byte |
| CLI-Wallzeit | 86,704 s | 82,690 s |
| Gebiets-Dateianreicherung | 1,380 s | 1,047 s |
| Abgetasteter Prozessbaum-RSS-Peak | 3,782 GiB | 3,786 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Query-RPCs sinken im vollständigen Acht-Fluss-Build um
**98,943 Prozent**. Einschließlich Indexerstellung,
Drop und der unveränderten Schema-99/100-Dateiaufrufe sinkt ihre Zahl um
**96,645 Prozent**, der gemessene
Gebietsverkehr beider Richtungen um **11,995 Prozent**.
Enthalten sind Hüllen, Schlüssel, Metadaten, Koordinaten und Zeilenenden.
Alle übrigen Workeraufrufe sind ausgeschlossen; diese Werte beschreiben nicht
den gesamten IPC des Regionalbuilds. Die Zahl der GEOS-Prüfungen bleibt gleich.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen bytegleich.
Die **757** geordneten Deskriptoren (acht Hauptpfade, 749 Zweigpunkte) stimmen
in Flusskennung, Modus, Koordinatenzahl und SHA-256 der tatsächlichen Koordinaten
überein. Der Batchlauf benötigt für jeden der acht Flüsse genau ein Paket.
Die Buildberichte sind nach Entfernen ausschließlich von `slowest_phase` gleich.

Gegenüber der vorherigen #478-Abnahme stimmen 607 Dateien weiterhin bytegenau
überein. Die einzige Differenz ist `impressum.html`: Der auf `main` bereits
vorhandene Footer aus Commit `a0f6eb6` wird unverändert übernommen und ist in
beiden neuen Builds gleich. Sein veröffentlichter Hash entspricht der
aktuellen Quelldatei. Diese Änderung wird nicht als Batch-Regressionsdifferenz
versteckt, sondern im Nachweis einzeln ausgewiesen.

Beide Läufe bauen acht Flüsse neu, ohne Cachetreffer, Batchfehler, Stagingreste
oder Eingriff des 7-GiB-Wächters. Je ein Worker und ein gehaltener GEOS-Kontextthread
werden beobachtet; die Modelle nutzen maximal zwei Modellworker und vier
Modellthreadstarts. Nach Drop sind Indexzahl, gebuchte Gebietsbytes und
GEOS-Kontextthread null; nach dem Build bleibt kein Worker übrig.
Zeit und RSS sind Werte eines Messpaars, keine allgemeine Laufzeitgarantie.
Der RSS-Sampler kann geteilte Speicherseiten mehrfach zählen.

**1.010 verschiedene Python-Fälle** (89 neue, 921 bestehende), **64 Rust-Tests**,
Formatprüfung und Clippy `--all-targets -- -D warnings` bestehen. Die neuen
Tests vergleichen alle Gebietsreferenzfälle mit Rust und Compare und prüfen
Paketgrenzen bis 2.048 Zweigpunkte, Reihenfolge, Objektidentität,
Feldreihenfolge, Metadatenmutation, fehlerhafte Schemata/Schlüssel/Antworten,
Indexverwendung nach Fehlern, leere Pakete und Dateierhalt nach Fehler im
zweiten Paket. Freie Adapter und Einzelabfragen bleiben geprüft. Die vollständige
Python-Suite wurde nicht ausgeführt.

Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-query-batches-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, echte Framegrößen, sämtliche
Abfragedeskriptoren, Testlogs, Close-Prüfungen und alle öffentlichen Dateihashes.

Als nächstes können Gebietszuordnung und Dateiaktualisierung im Worker
zusammengeführt werden, damit die Ergebnis-Metadaten nicht mehr durch Python
zurück zum Worker übertragen werden müssen.
