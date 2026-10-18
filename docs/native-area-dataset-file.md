# Hauptpfadkoordinaten aus der gehaltenen Region

`area_file_dataset` (Schema 106) verbindet den gehaltenen Gebietsindex mit
einem vorhandenen regionalen Quelldatensatz. Python sendet nur beide Schlüssel,
Flusskennung, Eingabe-/Stagingpfad und Dateigrenze. Die Schema-99-Dateiansicht,
Node-ID-Liste und Hauptpfadkoordinaten werden für diese Gebietszuordnung nicht
mehr zwischen Python und Rust übertragen.

Rust liest und validiert die Modelldatei einmal und verarbeitet anschließend
genau diesen Speicherinhalt: Hauptpfad-IDs nachschlagen, Zweigpunkte lesen,
GEOS-Abfragen ausführen und Metadaten schreiben. Fehlt ein Hauptpfadknoten,
bleibt die gesamte Intersect-Abfrage wie bisher leer; Zweigpunkte werden
weiterhin zugeordnet. Integer-IDs außerhalb des nativen i64-Bereichs gelten
als fehlend. Alle Hauptpfadwerte werden trotzdem auf Integer-Typ geprüft.
Gebietsregeln, Sortierung, Metadatenreihenfolge und interne Pakete mit höchstens
1.024 Abfragen teilen sich die Implementierung mit Schema 105.

Die Bestätigung enthält ausschließlich Schema, Flusskennung, Zielpfad, Länge
und SHA-256. Python prüft sie mit derselben blockweisen Dateikontrolle wie
Schema 100/105; erst danach veröffentlicht der bestehende Stagingkontext
atomar. Eingabe-/Ausgabelimits, falsche Schlüsseltypen, ungültige Modelle und
Koordinaten oder beschädigte Bestätigungen ersetzen keine Originaldatei.
Schema 106 benötigt keinen Hash aus einer früheren Dateiansicht, weil es
keine solche getrennte Ansicht mehr verwendet. Änderungen durch andere
Prozesse an der Datei werden dadurch nicht gesperrt.

Der regionale Standardpfad nutzt Schema 106 nur bei einer intern besessenen,
nativ vorbereiteten PBF-Region, freigegebener vollständiger Python-Region,
vorbereitetem PBF-Gebietsindex und Rust-Modell-/Gebietsbackends. Der vorhandene
native Quelldatensatz und sein Regionalindex bleiben bis zum Ende der
Gebietszuordnung reserviert; danach werden sie vor Manifest und weiteren
globalen Adaptern freigegeben. Es wird kein zweiter Knotenindex angelegt.
Die verlängerte Lebensdauer ist eine bewusste Änderung; die Paketgrenze ist
keine RSS-Grenze. Die Gebietsphase enthält nun auch diese spätere Freigabe.

Aufrufer können `native_dataset_key` ausdrücklich übergeben. Ohne diesen
Schlüssel bleiben Schema 99/105 beziehungsweise die bisherigen Adapter aktiv.
Öffentliche Metadatenänderungen und sämtliche Compare-Konfigurationen behalten
ihre bisherigen Prüfungen. Ein fremder, gelöschter oder typfalscher Schlüssel
wird abgewiesen; es gibt keinen stillen Retry gegen eine andere Datenquelle.

Worker für Schema 106 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Prüfungen

1.199 verschiedene Python-Fälle (82 neue, 1.117 bestehende) und 64 Rust-Tests
bestehen; Rust-Formatprüfung und Clippy `--all-targets -- -D warnings` sind grün.
Nach der abschließenden Verschiebung der Quellenfreigabe in die Gebietsphase
wurden die vier betroffenen Lebensdauer-/Fehlerprüfungen erneut ausgeführt.
Die vollständige Python-Suite wurde nicht ausgeführt.

Die neuen Fälle prüfen alle 28 Gebietsreferenzen gegen Python, Q-/R-/W-Kennungen,
leere/einzelne Pfade, fehlende und sehr große IDs, Paketgrenzen bis 2.048
Zweigpunkte, fehlerhafte Anfragen und Bestätigungen sowie unveränderte Dateien
und nutzbare Indizes nach Fehlern. Normale Adaptertests verbieten Python-
Dateiansichten, vollständige Dateilesungen und jeden Zugriff auf die übergebene
Python-Knotenabbildung. Vollständige PBF-Builds prüfen Einzel- und Batchmodelle,
Freigabe vor Manifest und das Aufräumen beider Indizes bei Fehlern.

Weitere Python-Dateilesungen bleiben außerhalb dieses Schritts bestehen:
Insbesondere liest `RetainedRegionalIndex.publication_dataset()` noch
Modelldateien, um zusätzliche Hauptpfadknoten für die globale Python-Ansicht
zu sammeln. Diese Sammlung und weitere globale Orchestrierung sind mögliche
nächste Schritte.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Acht-Fluss-Builds verwenden dieselbe gepinnte Niedersachsen-PBF,
denselben finalen Quellstand und dasselbe Release-Binary: Elbe, Oker,
Mühlengraben, Ise, Ilmenau, Böhme, Innerste und Leine; Batchgröße vier,
zwei Modellworker, ein Buildjob und 6.144 MiB logisches Cachebudget.
Während beider Läufe laufen keine Tests oder Compiler.

Die Kontrolle entfernt allein `native_dataset_key` am Gebietsadapter und
schließt die regionale Quelle unmittelbar nach Export der Python-Publikations-
ansicht. Das stellt die Schema-99/105-Aufrufe und die frühere Quellenfreigabe
vor der Gebietsphase wieder her. Der Standardlauf verwendet Schema 106
und die spätere Quellenfreigabe. Beide Kontrolländerungen stehen vollständig
im gespeicherten Messskript.

| Messgröße | Schema 99/105 | Schema 106 |
| --- | ---: | ---: |
| Logische geometrische Prüfungen | 757 | 757 |
| Schema-99-Dateiansichten | 8 | 0 |
| Schema-105-Datei/Abfrage-Aufrufe | 8 | 0 |
| Schema-106-Datei/Quellen-Aufrufe | 0 | 8 |
| Indexerstellung und Drop | 2 | 2 |
| Gebiets-RPCs einschließlich Dateien | 18 | 10 |
| Anfrageframes | 458.076 Byte | 4.402 Byte |
| Antwortframes | 616.051 Byte | 351.226 Byte |
| Gebietsverkehr beider Richtungen | 1.074.127 Byte | 355.628 Byte |
| CLI-Wallzeit | 89,245 s | 88,342 s |
| Gebietsphase (106 mit Quellenfreigabe) | 1,170 s | 2,391 s |
| Abgetasteter Prozessbaum-RSS-Peak | 3,849 GiB | 3,838 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Zahl der Gebietsaufrufe einschließlich Dateien, Indexerstellung und Drop
sinkt um **44,444 Prozent**, ihr gemessener Verkehr beider Richtungen um
**66,891 Prozent**. Enthalten sind tatsächliche Frames mit Hüllen, Schlüsseln,
Pfaden und Zeilenenden. Alle anderen Workertransfers sind ausgeschlossen;
die Werte beschreiben nicht den gesamten Regional-IPC.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen bytegleich und
stimmen außerdem mit der #482-Abnahme überein, einschließlich des Impressum-Footers.
Die Buildberichte sind nach Entfernen ausschließlich von `slowest_phase` gleich.
Aus beiden veröffentlichten Modellsätzen ergeben sich dieselben 757 logischen
Abfragen: acht Hauptpfade und 749 Zweigpunkte. Die Kontrolle protokolliert
757 Koordinatendeskriptoren aus den tatsächlichen Hauptpfad-Anfragen und der
hashgebundenen Zweigansicht. Für Schema 106 wurde keine zusätzliche native
Koordinaten-Abfragespur eingebaut. Die unabhängigen Fixture-Referenzen und die
bytegleichen öffentlichen Ergebnisse prüfen die neue Quellenauflösung.

Beide Läufe bauen acht Flüsse ohne Cachetreffer, Batchfehler, Stagingreste oder
Eingriff des 7-GiB-Wächters. Beobachtet werden je ein Worker und ein gehaltener
GEOS-Kontextthread; maximal zwei Modellworker und vier Modellthreadstarts.
Die Lebensdauerproben bestätigen die Änderung: In der Kontrolle ist die
Quelle beim Drop des Gebietsindex bereits frei; im Standardlauf ist sie dort
noch gehalten und wird anschließend freigegeben. Danach sind Quellen- und
Regionalindex sowie Gebietsindex, dessen Reservierung und GEOS-Thread frei.
Nach Ende bleibt kein nativer Worker übrig.

Die Gebietsphase umfasst im Standardlauf zusätzlich die nun spätere
Quellenfreigabe. Ihre Zeiten sind deshalb nicht unmittelbar mit der bisherigen
isolierten Gebietsphase vergleichbar. Die CLI-Gesamtzeit und RSS-Werte stammen
aus einem Messpaar und belegen keine allgemeine Beschleunigung oder
Speicherzusage. Der RSS-Sampler kann geteilte Speicherseiten mehrfach zählen.

Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-dataset-file-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, beide Messskripte, tatsächliche Framegrößen,
Kontrolldeskriptoren, logische Abfragezahlen, Testlogs, Lebensdauerproben und
sämtliche öffentlichen Dateihashes.
