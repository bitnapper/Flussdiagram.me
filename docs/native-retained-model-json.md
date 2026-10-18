# River-JSON direkt aus gehaltenen Batch-Modellen

Schema 97 (`model_json_file`) schreibt `river.json` aus dem fertigen Modell im
Rust-Worker. Python überträgt Modellschlüssel, Flusskennung, temporären Pfad und
die aktuellen Publikationsmetadaten als geordneten JSON-Text. Die vollständigen
Modellfelder werden für diesen Export nicht erneut an Rust gesendet. Die
Metadaten enthalten weiterhin die nach der Modellbildung ergänzten OSM-Objekte
und QA-Ergebnisse; auch die nativen Metadaten sind darin enthalten.

Rust prüft Schlüsselbesitz und Q-/R-/W-Kennung über dieselbe Publikationsgrenze
wie SVG und GeoJSON. Der Schreiber verwendet die Feldreihenfolge und optionalen
Standardwerte der Python-Dataclasses einschließlich verschachtelter Ereignisse,
Verzweigungen, Passagen, Empfänger und Quellen. Die bekannten Präfixreihenfolgen
von Verzweigungs-Dictionaries werden wiederhergestellt. Für R-/W-Identitäten
bleibt `wikidata_id` null und `river_id` steht am Ende. Geordneter Metadaten-Text
bewahrt Unicode, große Ganzzahlen, doppelte nach String konvertierte Schlüssel
und die Python-Zahlenschreibweise. Das setzt ein fertiggestelltes natives Modell
voraus; der allgemeine freie JSON-Schreiber bleibt Schema 84.

Der Worker antwortet mit Schema, Flusskennung, Pfad und Bytezahl. Python prüft
die exakte Bestätigungsform, positive Bytezahl, Dateilimit, tatsächliche Länge,
lesbares JSON-Objekt und öffentliche Identität. Compare vergleicht zusätzlich
alle Bytes gegen `model.as_dict()`. Erst danach wird die Datei atomar
veröffentlicht. Fehler erhalten eine vorhandene Zieldatei und entfernen Staging.
Ein Dateilimitfehler nach erfolgreicher Antwort lässt die Session benutzbar.
Modellhandles und logische Budgetbuchung bleiben unverändert.

Der native Website-Batch verwendet den gehaltenen Export automatisch. Ohne
Modellschlüssel bleibt der freie Export verfügbar; ein gehaltener Schlüssel
benötigt die besitzende Worker-Session. Andere Ausgabeadapter lesen weiterhin
das vollständige Modell über Schema 87. Python serialisiert weiterhin die
Metadaten; vollständig native Publikation bleibt offen. Der vollständige Graph
bleibt bis zum Drop gehalten. Ein neu gebauter Worker mit Schema 97 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und dasselbe neue
Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads, ein
Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf ignoriert ausschließlich den gehaltenen Modellschlüssel beim
Modell-JSON-Export und verwendet den freien Schema-84-Schreiber. Der gehaltene
Lauf verwendet für die ersten acht Exporte Schema 97. Anschließend ergänzt
die Regionalpipeline Verwaltungsgebiete und schreibt in beiden Läufen alle
acht Dateien erneut mit Schema 84. Diese Nachbearbeitung ändert auch
`junction_areas` der Verzweigungen und ist noch kein gehaltener Export. Alle
16 Aufrufe sind in der folgenden Gesamtmessung enthalten. Dies ist kein
historischer Binary-Vergleich.

| Messgröße | Freies Modell, Schema 84 | Gehaltenes Modell, Schema 97 |
| --- | ---: | ---: |
| Alle `river.json`-Aufrufe | 16 | 16 |
| Anfrageframes | 4.538.765 Byte | 3.139.117 Byte |
| Antwortframes | 1.628 Byte | 2.512 Byte |
| Beide Richtungen zusammen | 4.540.393 Byte | 3.141.629 Byte |
| CLI-Wallzeit | 92,288 s | 91,705 s |
| Summe Datenexport-Phasen | 1,740 s | 1,636 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,177 GiB | 4,178 GiB |
| Öffentliche Dateien | 608 | 608 |

Die Anfrageframes sinken um **30,838 %**. Der gesamte
für `river.json` gemessene Verkehr sinkt um **1.398.764 Byte /
30,807 %**. Alle acht Flüsse übertragen insgesamt weniger
Bytes. Die acht anfänglichen Exporte allein sparen
**63,604 %** Anfragebytes und
**63,540 %** in beiden Richtungen.
Enthalten sind Hülle, Zeilenende, sämtliche aktuellen Metadaten,
Schlüssel, Identität, Ausgabepfad und Bestätigungen. Andere JSON-Artefakte und
sonstiger IPC-Verkehr sind ausgeschlossen. Die Datenexport-Zeit enthält auch
GeoJSON und ist keine isolierte JSON-Messung. Ein Messpaar belegt keine
allgemeine Beschleunigung oder Skalierung.

Alle **608 öffentlichen Dateien** stimmen zwischen beiden Läufen und mit dem
vorherigen Schema-96-Nachweis für primäre SVGs bytegenau überein. Optionale
zusätzliche Standalone-SVGs sind nicht Teil dieser Abnahme. Die Buildberichte
sind nach Entfernung lediglich von `slowest_phase` gleich. Acht Flüsse werden
ohne Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes
Staging veröffentlicht. Beide Läufe verwenden je einen Rust-Prozess, vier
Modellthreadstarts und höchstens zwei aktive Modellworker; danach bleiben keine
Worker übrig. Der RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten
mehrfach zählen. Die Abnahme umfasst acht Flüsse, nicht den gesamten Katalog
oder Deutschland. Der gehaltene Graph und seine Budgetbuchung bleiben erhalten.

Validierung: **853 verschiedene Python-Prüffälle**
(327 gezielt, 526 weitere),
**64 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Neue Fälle prüfen native Batch-Modelle mit einem und zwei Workern,
Publikationsmetadaten, Standardwerte, Q-/R-/W-Kennungen, Unicode, große
Metadaten-Ganzzahlen, doppelte konvertierte Schlüssel und Zahlenschreibweise.
Fehlerfälle prüfen Schemas, Besitzer, unbekannte Felder, manipulierte
Bestätigungen und Dateien, Compare, Bytegrenzen, unveränderte Budgets,
benutzbare Session, erhaltene Zieldateien und Staging-Cleanup. Ein älterer Test
des freien Schreibers wurde auf dessen bestehenden Schema-84-Texttransport
aktualisiert. Die komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-retained-model-json-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, Framegrößen beider Richtungen
je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.
