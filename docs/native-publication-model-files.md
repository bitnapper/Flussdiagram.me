# Hauptpfadknoten für die globale Publikation im Worker sammeln

`dataset_publication_files` (Schema 107) erhält statt einer zusätzlichen
Node-ID-Liste die Pfade der erfolgreich veröffentlichten Modelle und ihre
Flusskennungen. Rust sammelt die Hauptpfadknoten aus diesen Dateien und übergibt
die deduplizierten IDs an denselben konservativen Publikationsselektor wie
bisher. Die Auswahl von Gewässerflächen, Relationsmitgliedern und Fluss-Ways
sowie die Reihenfolge der ausgewählten Datensätze bleiben unverändert.

Der neue Leser übernimmt nur die Identitäts- und Hauptpfadfelder aus
der Eingabe. Unbenutzte Modellfelder werden nicht in einen vollständigen
Modellbaum dekodiert. Doppelte Felder folgen wie Python dem letzten Wert;
`-0` wird als Integer null behandelt. Hauptpfad-IDs müssen in den nativen
i64-Bereich passen, wie bereits beim bisherigen Node-ID-Anfragepaket.
Nicht vorhandene Knoten werden weiterhin vom vorhandenen Selektor ausgefiltert.
Q-Kennungen werden gegen `wikidata_id`, R-/W-Kennungen gegen `river_id` bei
gleichzeitigem `wikidata_id: null` geprüft. Diese Dateizuordnung wird nun
ausdrücklich validiert. Dateigrößen sind pro Modell begrenzt.

Die Antwort enthält Schema, Quellschlüssel und die bisherige Auswahl aus
`node_ids`, `way_ids`, `relation_ids`. Python prüft Hülle, Schlüssel, ID-Typen,
i64-Bereich und Duplikatfreiheit, bevor Datensätze exportiert werden.
Alle Modelle müssen erfolgreich gelesen sein, bevor eine Auswahl zurückkommt.
Fachliche Anfrage- und Dateifehler verändern die gehaltene Quelle und fremde
Cachewerte nicht; sie bleiben anschließend nutzbar. Strukturell defekte äußere
Protokollframes behalten das bisherige Abbruchverhalten der Worker-Session.
Es gibt keine stillen Wiederholungen oder einen automatischen Rückfall auf
Python-Dateilesungen.

`RetainedRegionalIndex.publication_dataset()` verwendet die neue Operation.
Die bisherige direkte `dataset_publication_select`-Operation bleibt verfügbar.
Der anschließende Datensatzexport und die Python-Ansicht für globale Adapter
bleiben bestehen; dieser Schritt beseitigt die dortige Sammlung der
Hauptpfadknoten und deren zusätzliches Anfragepaket. Die bestehende frühe
Gebietsvorbereitung, Schema-106-Gebietszuordnung und Quellenfreigabe bleiben
unverändert. Quellen- und Gebietsbudget werden nicht zusätzlich reserviert.

Worker für Schema 107 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Prüfungen

1.332 verschiedene Python-Fälle und 64 Rust-Tests bestehen; Rust-Formatprüfung
und Clippy `--all-targets -- -D warnings` sind grün. Die 74 neuen Fälle prüfen
Auswahl-/Exportgleichheit über die Gewässerflächenreferenzen, Identitäten,
doppelte JSON-Felder, unverwendete große Werte, Typ-/Größenfehler, fehlerhafte
Antworten, leere Eingaben und den Erhalt der Quelle nach fachlichen Fehlern.
Die globale Adapterprüfung verbietet Python-Modelllesungen. Vollständige
PBF-Builds prüfen das Aufräumen von Quellen- und Gebietsindex bei Fehlern.

Die 1.258 bestehenden Fälle umfassen die vorherigen 1.199 und 59 zusätzliche
Prüfungen der kompakten Python-Ansicht und nativen Regionsvorbereitung.
Die vollständige Python-Suite wurde nicht ausgeführt.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Acht-Fluss-Builds verwenden dieselbe gepinnte Niedersachsen-PBF,
denselben finalen Quellstand und dasselbe Release-Binary: Elbe, Oker,
Mühlengraben, Ise, Ilmenau, Böhme, Innerste und Leine; Batchgröße vier,
zwei Modellworker, ein Buildjob und 6.144 MiB logisches Cachebudget.
Während beider Läufe laufen keine Tests, Compiler oder Downloads.

Die Kontrolle ersetzt ausschließlich `publication_dataset()` durch die
vorherige Python-Implementierung aus #483. Sie liest die acht Modelle,
sammelt Hauptpfadknoten und ruft den bestehenden Selektor auf. Der Standardlauf
verwendet Schema 107. Gebietszuordnung mit Schema 106 und Quellenlebensdauer
bleiben in beiden Läufen unverändert. Die exakte Kontrollmethode und beide
Messskripte stehen im Nachweis.

| Messgröße | Python-Knotensammlung | Schema 107 |
| --- | ---: | ---: |
| Python-Modelllesungen im Publikationsadapter | 8 | 0 |
| Auswahl-RPCs | 1 | 1 |
| Datensatzexport-RPCs | 117 | 117 |
| Auswahl-Anfrage | 213.820 Byte | 8.135 Byte |
| Auswahl-Antwort | 5.146.594 Byte | 5.146.679 Byte |
| Auswahlverkehr beider Richtungen | 5.360.414 Byte | 5.154.814 Byte |
| Gesamter Publikationsverkehr | 51.605.723 Byte | 51.400.123 Byte |
| Vorbereitung der Publikationsdaten | 3,745 s | 3,773 s |
| CLI-Wallzeit | 88,125 s | 83,131 s |
| Abgetasteter Prozessbaum-RSS-Peak | 3,727 GiB | 3,780 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Auswahl-Anfrage sinkt um **96,195 Prozent**, der Auswahlverkehr
beider Richtungen um **3,836 Prozent**. Einschließlich aller 117 anschließenden
Datensatzexporte sinkt der Publikationsverkehr um **0,398 Prozent**.
Die Zahl der Aufrufe bleibt bei 118. Gemessen werden tatsächliche Anfrage- und
Antwortframes innerhalb von `publication_dataset()`, einschließlich Hüllen,
Schlüsseln und Zeilenenden. Andere Workertransfers sind ausgeschlossen.
Die ausgewählten Datensätze werden weiterhin in die globale Python-Ansicht
exportiert; diese Übertragung macht den größten Teil des Verkehrs aus.

Beide Selektoren liefern exakt dieselbe geordnete Auswahl von **440.817 Nodes,
29.293 Ways und 1.558 Relations**, bestätigt durch denselben Auswahl-Hash.
Die vollständigen Antwortframes aller **117 Datensatzexporte** sind ebenfalls
bytegleich, einschließlich Reihenfolge und OSM-Inhalten. Alle **608 öffentlichen
Dateien** sind zwischen beiden Läufen bytegleich und stimmen außerdem mit der
#483-Abnahme überein, einschließlich des Impressum-Footers. Die Buildberichte
sind nach Entfernen ausschließlich von `slowest_phase` gleich.

Beide Läufe bauen acht Flüsse ohne Cachetreffer, Batchfehler, Stagingreste oder
Eingriff des 7-GiB-Wächters. Beobachtet wird je ein nativer Worker; maximal zwei
Modellworker und vier Modellthreadstarts. Nach Abschluss sind Quellen-,
Regional- und Gebietsindex sowie die Gebietsreservierung frei, und es bleibt
kein nativer Worker übrig. Zeit und RSS beschreiben ein einzelnes Messpaar;
eine allgemeine Beschleunigung oder Speicherverbesserung ist nicht belegt.
Der RSS-Sampler kann geteilte Speicherseiten mehrfach zählen.

Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-publication-model-files-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Kontrollmethode, Messskripte, echte Framegrößen,
Auswahl- und Exportantwort-Hashes, Testlogs, Lebensdauerprüfungen und sämtliche
öffentlichen Dateihashes.
