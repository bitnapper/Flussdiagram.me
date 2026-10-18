# Gebietszuordnung mit kompakter Dateiansicht

Die native Regionalpipeline liest bei der Gebietszuordnung kein vollständiges
River-Modell mehr in ein Python-Dictionary ein. Schema 99
(`--river-area-view`) liefert aus der vorhandenen `river.json` nur Hauptpfad,
Koordinaten der direkten Verzweigungen, Flusskennung und SHA-256 der Eingabe.
Knotenkennungen werden als Dezimaltext übertragen und in Python verlustfrei
in Ganzzahlen umgewandelt. Die bestehenden Gebietsabfragen und ihre GEOS-/Compare-
Prüfungen verwenden diese kleine Ansicht.

Schema 100 (`--river-area-update`) erhält die berechneten Gebietslisten und
den Eingabe-Hash. Rust liest die Datei begrenzt, prüft Identität und Hash und
verwendet denselben geordneten Gebiets-Schreiber wie Schema 98. Eine zwischen
Ansicht und Update veränderte Datei wird nicht überschrieben. Die neuen
Aufrufe benötigen keine Modell- oder Regionshandles und verlängern deren
Lebensdauer nicht. Schema 98 bleibt für bestehende Aufrufer verfügbar.

Die Update-Bestätigung enthält exakte Schema-/Identitäts-/Pfadfelder,
positive Bytezahl und Ausgabe-SHA-256. Python prüft Form und Grenzen und liest
die Stagingdatei in Blöcken von höchstens 64 KiB. Länge und Hash müssen stimmen,
bevor die Datei atomar veröffentlicht wird. Die vollständige JSON-Struktur
und Identität prüft der native Schreiber vor dem Schreiben. Die Python-
Ausgabekontrolle konstruiert kein vollständiges Modell mehr. Fehler erhalten
das Original, entfernen Staging und lassen erfolgreich antwortende Sessions
benutzbar. Hashprüfung ersetzt dabei keine unabhängige semantische Referenz:
Compare liest absichtlich das volle Python-Modell und vergleicht sowohl Ansicht
als auch sämtliche Ausgabebytes.

Der Python-Modellbackend bleibt auf seinem bisherigen Pfad. Im nativen Backend
sind weiterhin Python-Orchestrierung, Gebietsgeometrien, Gebietsabfragen und
kleine Ergebnislisten beteiligt. Andere globale Publikationsadapter lesen
weiterhin Modelle; vollständig native Veröffentlichung ist damit nicht fertig.
Die zusätzliche Ansicht verursacht einen weiteren IPC-Aufruf pro Datei und
überträgt Pfad-/Koordinateninformationen. Die Ausgabe wird weiterhin vollständig
vom Datenträger gelesen, jedoch blockweise ohne Python-JSON-Dekodierung.
Worker-Session und eigenständiger Prozess werden unterstützt. Worker mit
Schema 99/100 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds verwenden dieselbe gepinnte Niedersachsen-PBF, dasselbe
neue Release-Binary und acht Flüsse: Elbe, Oker, Mühlengraben, Ise, Ilmenau,
Böhme, Innerste und Leine. Batchgröße vier, zwei native Modellthreads, ein
Python-Buildjob, keine parallelen Tests oder Compiler. Die kontrollierte
Referenz ersetzt nur `enrich_area_file` durch das bisherige Python-Modelllesen
und den Schema-98-Schreiber. Der neue Lauf verwendet Schema 99/100. Beide
verwenden unverändert acht Schema-97-Modell-Exporte. Ein historisches Binary
wird nicht als Vergleich verwendet.

| Messgröße | Python-Modell und Schema 98 | Dateiansicht und Schema 99/100 |
| --- | ---: | ---: |
| Vollständige Python-Modell-Dekodierungen in der Gebietsstufe | 16 | 0 |
| `Path.read_text` für River-JSON in dieser Stufe | 8 | 0 |
| Gebiets-Datei-RPCs | 8 | 16 |
| Alle Modell-/Gebiets-Datei-RPCs | 16 | 24 |
| Gebiets-Anfrageframes | 143.456 Byte | 146.532 Byte |
| Gebiets-Antwortframes einschließlich Ansicht | 1.858 Byte | 267.323 Byte |
| Gesamter gemessener Datei-IPC, beide Richtungen | 947.815 Byte | 1.216.356 Byte |
| CLI-Wallzeit | 137,364 s | 132,674 s |
| Gesamte Gebiets-Nachbearbeitung | 2,211 s | 2,119 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,180 GiB | 4,179 GiB |
| Öffentliche Dateien | 608 | 608 |

In dieser Stufe entfallen **alle 16 vollständigen Python-Modell-Dekodierungen**:
vorher je eine für die Eingabe und die Schema-98-Ausgabekontrolle pro Fluss.
Der gemessene Datei-IPC **steigt um 268.541 Byte /
28,333 %**. Die Ansicht verursacht einen zusätzlichen
Aufruf pro Fluss und überträgt die Hauptpfad-Knotenkennungen und Zweigkoordinaten.
Die Messung zählt tatsächliche Anfrage-/Antwortframes einschließlich Hüllen,
Zeilenenden, Ansichten, Hashes, Gebietslisten und Bestätigungen. Andere IPC-
Aufrufe sind ausgeschlossen. Die anfänglichen Schema-97-Frames sind bytegleich.
Die Gebietszeit umfasst weiterhin Abfragen, natives Dateilesen/-parsen,
Schreiben und blockweises Python-Dateilesen. Ein Messpaar belegt keine allgemeine
Geschwindigkeits- oder Speicherverbesserung.

Alle **608 öffentlichen Dateien** sind innerhalb dieses
Paars bytegleich; die Buildberichte unterscheiden sich nach Entfernung lediglich
von `slowest_phase` nicht. Alle **64 Flussdateien**
stimmen auch mit dem Schema-98-Nachweis überein. Gegenüber jenem älteren
Gesamtnachweis gibt es 1 abweichende
Dateien; der aktuelle Stand enthält zusätzlich das zwischenzeitlich auf `main`
ergänzte Fediverse-Creator-Metatag. Die vollständige Differenzliste ist im
Nachweis enthalten. Beide aktuellen Läufe enthalten diese Benutzeränderung.

Acht Flüsse werden ohne Cachetreffer, Batchfehler, Eingriff des Speicherwächters
oder übriggebliebenes Staging veröffentlicht. Beide Läufe verwenden je einen
Rust-Prozess, vier Modellthreadstarts und maximal zwei aktive Modellworker;
nachher bleiben keine Worker übrig. RSS wird alle 50 ms abgetastet und kann
geteilte Seiten mehrfach zählen. Es werden primäre SVGs geprüft, keine optionalen
zusätzlichen Standalone-SVGs; der ganze Katalog und Deutschland bleiben außerhalb
dieser Abnahme.

Validierung: **757 verschiedene Python-Prüffälle**
(360 gezielt, 397 weitere),
**64 Rust-Tests**, Formatprüfung und Clippy `--all-targets -- -D warnings`
bestanden. Neue Fälle prüfen Q-/R-/W-Kennungen, große Knotennummern,
Gebietsabfragen, Session und Prozess, Rust und Compare. Sie verbieten vollständige
Python-Dateileser, begrenzen jeden Leseaufruf auf höchstens 64 KiB und prüfen
Ansichts-/ACK-/Hashfehler, veränderte Quellen, Ausgabetampering, Grenzen,
Originalerhalt, Cleanup und Session-Benutzbarkeit. Schema-98- und Regional-
Regressionsfälle bestehen weiter. Die komplette Python-Suite wurde nicht ausgeführt.
Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-file-view-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, Dekodierzähler, tatsächliche
Framegrößen, Artefakthashes und Messgrenzen.
