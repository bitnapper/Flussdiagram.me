# Gebietszuordnung und Dateiaktualisierung im Worker

`area_file_enrich` (Schema 105) kombiniert die gehaltenen GEOS-Abfragen mit
der Aktualisierung von `river.json`. Python sendet Indexschlüssel, Pfad,
Hash der Schema-99-Ansicht, Dateigrenze, Stagingziel und Hauptpfadkoordinaten.
Rust liest die Zweigkoordinaten aus derselben hashgebundenen Eingabedatei,
fragt den vorhandenen GEOS-Kontextthread in Paketen mit höchstens 1.024
Einträgen ab und schreibt die Metadaten unmittelbar in das Modell.
Die Antwort enthält nur Flusskennung, Zielpfad, Länge und SHA-256.
Ergebnislisten und das bisherige `areas_json`-Rückpaket entfallen.

Polygonregeln, Sortierung und Kontextlebensdauer verwenden den vorhandenen
Index. Die öffentliche Metadatenreihenfolge bleibt `object_type`, `osm_id`,
`category`, `name`, `wikidata_id`, `admin_level`, `boundary`, bei Punkten
gefolgt von `match`. Die bestehende Datei-Serialisierung erhält beliebig große
Modell-Integer, Python-Zahlenschreibweise und Feldreihenfolge.

Die Datei wird erst nach erfolgreichen Abfragen, Modellprüfungen und Kontrolle
der Ausgabegröße geschrieben. Python prüft die Bestätigung und liest das
Stagingergebnis weiterhin in Blöcken von höchstens 64 KiB zur Längen-/Hashprüfung.
Erst danach erfolgt die bestehende atomare Veröffentlichung. Eine Änderung
der Eingabedatei seit der Ansicht, fremde Indizes, ungültige Koordinaten,
fehlerhafte Bestätigungen oder Compare-Abweichungen ersetzen keine Originaldatei.

Der gemeinsame Pfad gilt für unveränderte öffentliche Metadaten und einen
Gebietsindex in derselben Worker-Session. Änderungen an Werten, Typen oder
Feldreihenfolge wählen den bisherigen Schema-104/100-Adapter. Python-Indizes,
freie Adapter und Indizes anderer Sessions behalten diesen Pfad ebenfalls.
Ein Compare-Gebietsindex mit reinem Rust-Dateibackend verwendet ebenfalls den
bisherigen Adapter, damit seine unabhängige Geometrieprüfung erhalten bleibt.
Compare berechnet die Erwartung über die vorhandene Python-Geometriereferenz
und prüft die vollständigen Ausgabebytes. Dieser Modus liest dazu das Modell
in Python; der normale native Pfad benötigt diese vollständige Python-Kopie nicht.

Schema 99 und die Hauptpfad-Koordinatenbildung bleiben zunächst in Python
gesteuert. Die Paketgrenze begrenzt die Zahl der GEOS-Abfragen pro Auftrag,
keinen Gesamt-RSS. Modell, Abfragekoordinaten und Ergebnisse können innerhalb
des Workers weiterhin gleichzeitig Speicher belegen. Frühe Indexvorbereitung
und Budgetreservierung aus #478 bleiben aktiv.

Worker für Schema 105 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Prüfungen

1.117 verschiedene Python-Prüffälle (107 neue, 1.010 bestehende) und 64
Rust-Tests bestehen. Rust-Formatprüfung und Clippy `--all-targets -- -D warnings`
sind erfolgreich. Die vollständige Python-Suite wurde nicht ausgeführt.

Die neuen Fälle prüfen alle 28 Gebietsreferenzfälle mit Rust und Compare,
fehlende Hauptpfadknoten, beliebig große Node-IDs, Q-/R-/W-Flusskennungen,
Paketgrenzen bis 2.048 Zweigpunkte, unveränderte Feldreihenfolge und die
Fallbacks bei veränderten öffentlichen Metadaten, einschließlich numerischer
Typänderungen. Fehlerhafte Anfragen, Fremdschlüssel, Eingabeänderungen,
Ausgabelimits, beschädigte oder fehlende Stagingdateien und ungültige
Bestätigungen erhalten die Originaldatei und den nutzbaren Gebietsindex.
Compare erkennt auch eine abweichende Datei mit passend gefälschtem Hash.
Normale native Tests verbieten vollständige Python-Dateilesungen.

Die bisherigen Schema-104-Fehlertests erzwingen ihren weiterhin verfügbaren
Adapterpfad, damit korrumpierte Pakete und Fehler im zweiten Paket weiterhin
die tatsächliche Schema-104-Validierung prüfen.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds der gepinnten Niedersachsen-PBF verwenden denselben finalen
Quellstand und dasselbe Release-Binary: Elbe, Oker, Mühlengraben, Ise, Ilmenau,
Böhme, Innerste und Leine; Batchgröße vier, zwei Modellworker, ein Buildjob und
6.144 MiB logisches Cachebudget. Im Kontrolllauf wird ausschließlich
`can_enrich_file` deaktiviert: Schema 104 fragt weiterhin gebündelt ab,
Schema 100 aktualisiert die Datei. Der zweite Lauf verwendet Schema 105.
Während dieses abschließenden Paars laufen keine Tests oder Compiler.

| Messgröße | Schema 104/100 | Schema 105 |
| --- | ---: | ---: |
| Geometrische Einzelprüfungen | 757 | 757 |
| Schema-99-Dateiansichten | 8 | 8 |
| Schema-104-Abfragepakete | 8 | 0 |
| Schema-100-Dateiaktualisierungen | 8 | 0 |
| Schema-105-Abfrage/Datei-Aufrufe | 0 | 8 |
| Indexerstellung und Drop | 2 | 2 |
| Gebiets-RPCs einschließlich Dateien | 26 | 18 |
| Anfrageframes | 657.778 Byte | 458.028 Byte |
| Antwortframes | 760.824 Byte | 616.035 Byte |
| Gebietsverkehr beider Richtungen | 1.418.602 Byte | 1.074.063 Byte |
| CLI-Wallzeit | 85,100 s | 83,728 s |
| Gebiets-Dateianreicherung | 1,039 s | 1,090 s |
| Abgetasteter Prozessbaum-RSS-Peak | 3,768 GiB | 3,839 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Gebiets-RPCs einschließlich Indexerstellung, Dateiaufrufen und Drop sinken
um **30,769 Prozent**, der gemessene Verkehr beider Richtungen um
**24,287 Prozent**. Gezählt sind die tatsächlichen Anfrage- und Antwortframes
mit Hüllen, Schlüsseln, Pfaden und Zeilenenden. Alle anderen Workertransfers
sind ausgeschlossen; diese Zahlen beschreiben nicht den gesamten Regional-IPC.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen bytegleich und
stimmen außerdem mit der #481-Abnahme überein, einschließlich des Impressum-Footers.
Die Buildberichte sind nach Entfernen ausschließlich von `slowest_phase` gleich.
Die 757 geordneten Abfragedeskriptoren stimmen überein: acht Hauptpfade und
749 Zweigpunkte, jeweils Flusskennung, Modus, Koordinatenzahl und SHA-256 der
Koordinaten. Für Schema 105 stammen die Hauptpfadkoordinaten aus dem echten
Aufruf; die Zweigdeskriptoren verwenden die Schema-99-Ansicht derselben
SHA-256-gebundenen Datei. Sie sind keine zusätzliche native GEOS-Abfragespur.
Die bytegleichen Ergebnisse und die Referenztests prüfen die Zuordnung selbst.

Beide Läufe bauen acht Flüsse ohne Cachetreffer, Batchfehler, Stagingreste oder
Eingriff des 7-GiB-Wächters. Je ein Worker und ein gehaltener GEOS-Kontextthread
werden beobachtet; maximal zwei Modellworker und vier Modellthreadstarts.
Nach Drop sind Gebietsindex, reservierte Bytes und Kontextthread frei; nach
Ende bleibt kein nativer Worker übrig. Zeit und RSS beschreiben ein Messpaar,
keine allgemeine Beschleunigung oder Speicherzusage. Geteilte Speicherseiten
können im Prozessbaum-RSS mehrfach zählen.

Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-file-enrichment-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, beide Messskripte, Framegrößen, Deskriptoren,
Testlogs, Lebensdauerprüfungen und sämtliche öffentlichen Dateihashes.
