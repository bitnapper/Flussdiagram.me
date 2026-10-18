# Gebietsmetadaten ohne vollständige Modell-Rückübertragung

Nach den Modell- und SVG-Exporten ergänzt die Regionalpipeline
`metadata.traversed_areas` und die `junction_areas` der direkten Verzweigungen.
Die gehaltenen nativen Batch-Modelle und die Region sind dann bereits
freigegeben. Der bisherige freie Schema-84-Schreiber sendete für jede Datei das
vollständige von Python gelesene und ergänzte Modell erneut zum Rust-Worker.

Schema 98 (`--river-area-json`) liest stattdessen die bestehende `river.json`
im Dateisystem. Python sendet Flusskennung, Eingabe-/Stagingpfad, Eingabegrenze
und nur die berechneten Gebietslisten als geordneten JSON-Text. Die bestehende
Gebietsberechnung und ihr GEOS-/Compare-Verhalten bleiben erhalten. Modelle
oder Graphen werden dafür nicht länger gehalten; der Adapter benötigt keine
Handles und unterstützt Worker-Session und eigenständigen Prozess.

Rust prüft Schema, Pfade, positive Eingabegrenze, Dateilänge, JSON-Struktur,
Q-/R-/W-Identität und die Anzahl der Zweige. Alle Änderungen werden vor dem
Schreiben validiert. Fehlende Metadaten und Gebiets-Schlüssel werden wie in
Python angehängt; vorhandene Schlüssel behalten ihre Position. Andere Felder,
Arrayreihenfolgen, Unicode, beliebig große Ganzzahltexte und die Python-
Gleitkommaschreibweise bleiben erhalten. Doppelte Objekt-Schlüssel werden wie
bei `json.loads` auf den letzten Wert an der ersten Schlüsselposition reduziert,
auch verschachtelt. Das unterscheidet diese Dateinachbearbeitung vom freien
Schema-84-Texttransport, der doppelte Mitglieder bewahrt.

Python prüft exakte Bestätigungsfelder, Schema, Kennung, Pfad, positive Bytezahl,
Ausgabegrenze, tatsächliche Dateilänge, lesbares JSON-Objekt und Identität.
Compare prüft zusätzlich alle Bytes gegen den bisherigen Python-Datensatz.
Erst danach ersetzt das Staging atomar die Originaldatei. Fehler erhalten die
Originaldatei, entfernen temporäre Dateien und lassen eine erfolgreich
antwortende Session benutzbar. Eingabe und Ausgabe haben getrennte Pfade.

Die Python-Regionalpipeline liest weiterhin das vollständige Modell für die
Gebietsabfragen und ergänzt dessen Python-Dictionary. Andere Ausgabeadapter,
die Gebietsgeometrien und das Python-Orchestrieren sind nicht entfernt.
Vollständig native Publikation bleibt offen. Der native Pipelinepfad wählt den
Adapter automatisch; der Python-Pfad verwendet den bisherigen freien Schreiber.
Ein Worker mit Schema 98 ist erforderlich:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary: vier Flüsse pro Batch, zwei native Modellthreads und ein
Python-Buildjob. Es laufen keine Tests oder Builds nebenher. Der kontrollierte
Referenzlauf ersetzt ausschließlich `write_area_json` durch den bisherigen
freien Schema-84-Schreiber; der neue Lauf verwendet Schema 98. In beiden
Läufen bleiben die acht anfänglichen Schema-97-Modell-Exporte gleich. Alle
16 `river.json`-Schreibaufrufe sind in der Gesamtmessung enthalten. Dies ist
kein historischer Binary-Vergleich.

| Messgröße | Freie Gebiets-Neuschreibung, Schema 84 | Datei-Adapter, Schema 98 |
| --- | ---: | ---: |
| Gebiets-Schreibaufrufe | 8 | 8 |
| Gebiets-Anfrageframes | 2.338.146 Byte | 143.456 Byte |
| Gebiets-Antwortframes | 814 Byte | 1.858 Byte |
| Gebiets-Verkehr, beide Richtungen | 2.338.960 Byte | 145.314 Byte |
| Alle 16 JSON-Aufrufe, beide Richtungen | 3.141.461 Byte | 947.815 Byte |
| CLI-Wallzeit | 94,640 s | 91,917 s |
| Gesamte Gebiets-Nachbearbeitung | 1,439 s | 1,431 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,182 GiB | 4,068 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Gebiets-Anfrageframes sinken um **93,865 %**,
der Gebiets-Verkehr in beiden Richtungen um
**93,787 %**. Über alle 16
JSON-Aufrufe sinkt der gemessene Verkehr um **2.193.646 Byte /
69,829 %**. Alle acht Flüsse übertragen insgesamt weniger
Bytes. Hüllen, Zeilenenden, sämtliche Gebietslisten, beide Pfade, Identität,
Eingabegrenze und Bestätigungen sind enthalten. Die unveränderten initialen
Modell-Exporte übertragen in beiden Läufen gleich viele Bytes. Andere
JSON-Artefakte und sonstiger IPC-Verkehr sind ausgeschlossen. Die Gebietszeit
enthält Abfragen, Dateilesen und -schreiben; sie isoliert den Schreiber nicht.
Ein Messpaar belegt keine allgemeine Beschleunigung oder Skalierung.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen und zum
vorherigen Schema-97-Nachweis bytegleich. Die Buildberichte sind nach Entfernung
lediglich von `slowest_phase` gleich. Acht Flüsse werden ohne Cachetreffer,
Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging veröffentlicht.
Beide Läufe verwenden je einen Rust-Prozess, vier Modellthreadstarts und
höchstens zwei aktive Modellworker; danach bleiben keine Worker übrig. Der
RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten mehrfach zählen.
Die Abnahme umfasst acht Flüsse mit primären SVGs; optionale zusätzliche
Standalone-SVGs, der ganze Katalog und Deutschland sind nicht Teil dieses Paars.

Validierung: **686 verschiedene Python-Prüffälle**
(289 gezielt, 397 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Neue Fälle prüfen eigenständigen Prozess und Session, Rust und
Compare, Q-/R-/W-Kennungen, vorhandene und fehlende Gebiets-Schlüssel, doppelte
auch verschachtelte Schlüssel, große Metadaten-Ganzzahlen, Unicode und
Zahlenschreibweise. Weitere Fälle verwenden echte GEOS-Gebietsabfragen und
prüfen ungültige Eingaben, Grenzen, Bestätigungen, manipulierte Dateien,
erhaltene Originale, benutzbare Session und unveränderte Handles/Budgets.
Die komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-json-patch-20261018.json)
enthält Messskripte, Quell-/PBF-/Binary-Hashes, tatsächliche Framegrößen und
Artefakthashes sowie die Prüfungen und Messgrenzen.
