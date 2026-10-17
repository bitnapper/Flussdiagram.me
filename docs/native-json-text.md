# JSON-Publikation ohne typisierten Python-Zwischenbaum

Die kompakte Übergabe aus #448 spart Transportbytes, erzeugt aber weiterhin
für jeden JSON-Wert einen zusätzlichen Python-Typknoten. `write_json` verwendet
für `rust` und `compare` nun Schema 84 und `--raw-ordered-json`. Python erzeugt
mit seinem JSON-Encoder gewöhnlichen JSON-Text ohne Typobjekte. Der Text wird
als Zeichenkette durch das unveränderte Workerprotokoll übertragen: Dadurch
sortiert dessen `serde_json::Value`-Hülle keine inneren Objektschlüssel um und
verliert keine großen Ganzzahlen.

Rust validiert den Text und liest ihn über `RawValue`. Ganzzahl-Lexeme bleiben
unbegrenzt erhalten; Gleitkommazahlen werden mit `float_roundtrip` eingelesen
und mit der bestehenden Funktion `number` geschrieben. Objektfelder werden
in Eingabereihenfolge einschließlich doppelter Schlüssel verarbeitet. Das
ist auch für Python-Dictionaries mit `7` und `"7"` als verschiedenen Schlüsseln
nötig, die beide als `"7"` in der JSON-Ausgabe erscheinen. Strings werden
nativ dekodiert und erneut escaped. Rust kopiert den Eingabetext also nicht
einfach in die Datei.

Der native Schreiber füllt einen Ausgabepuffer; es entsteht kein vollständiger
`Ordered`-Baum. Pro Rekursionsebene werden Referenzen auf Arraywerte oder
Objektfelder gesammelt. Eingabe, Workerframe und Ausgabe liegen weiterhin im
Speicher; dies ist keine Streaming-Dateiverarbeitung und keine feste
Speichergrenze. Schema 52, Schema 83 und `ordered()` bleiben für bestehende
Aufrufer und die Referenztests verfügbar. Globale serde_json-Features und
Abhängigkeiten ändern sich nicht.

Für denselben Niedersachsen-Katalog mit 12.089 Einträgen sinkt der vollständige
Workerframe von 40.722.542 auf 23.473.178 Byte, rund 42,4 %. Gemessen wird mit
identischer Frame-ID, Ausgabeadresse und Zeilenumbruchoption einschließlich
der zusätzlichen Escapes des JSON-Strings. Dies ist keine RSS-Messung.

## Nutzung und Fehler

Die CLI-Optionen bleiben gleich. Der Rust-Worker muss neu gebaut werden:

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Der Python-Standardbackend bleibt unverändert. Native Schreiboperationen
laufen weiterhin über `staged_artifact`; erst nach gültiger Rückmeldung und
gegebenenfalls Bytevergleich wird die Datei veröffentlicht. Fehler beim
Validieren, Formatieren oder Übertragen erhalten vorhandene Artefakte. Ein
alter Worker lehnt die neue Operation ab, ohne stillen Backendwechsel.

## Verifikation

484 gezielte Python-Tests, 49 Rust-Tests, rustfmt und All-target-Clippy mit
`-D warnings` bestehen. Die gesamte Python-Suite wurde nicht erneut ausgeführt.

Vier frische vollständige Niedersachsen-Builds mit zwei Jobs, Metro und
Elbe/Oker/Mühlengraben, ohne Wiederverwendung; Reihenfolge vorher/nachher/
nachher/vorher. Während der Messungen liefen keine anderen Builds oder Tests.
Referenz ist #448 mit Schema 83, einschließlich dessen begrenzter
Wasserflächen-Anfrage.

| Stand | CLI, Lauf 1 / 2 | Wasserflächen-Publikation, Lauf 1 / 2 | Prozessbaum-Peak-RSS, Lauf 1 / 2 |
| --- | ---: | ---: | ---: |
| #448 | 69,47 / 68,71 s | 10,46 / 11,86 s | 4,221 / 4,222 GiB |
| JSON-Text | 59,41 / 57,87 s | 2,73 / 2,46 s | 4,221 / 4,224 GiB |

Die CLI-Zeit sinkt in diesen Läufen im Mittel von 69,09 auf 58,64 s,
rund 15,1 %. Die Wasserflächen-Publikation sinkt von 11,16 auf 2,59 s,
rund 76,8 %. Ein niedrigerer Gesamt-Peak-RSS ist nicht nachgewiesen.
Alle Läufe rendern drei Diagramme ohne Fehler, Wiederverwendung oder
Speicherschutzabbruch; drei native Worker werden gleichzeitig beobachtet.
Alle 475 veröffentlichten Dateien und die fachlichen Berichtsfelder stimmen
überein. Zeit-/Buildberichte, Backendfingerabdrücke, langsamste Phase und
Render-Cachezustände werden wie bisher separat behandelt. Zur älteren
Python-Referenz unterscheiden sich nur die inzwischen in main aktualisierten
Impressumsinhalte.

Bei den beiden neuen Builds bleiben zusätzlich 28 beziehungsweise 60 Dateien
in temporären Kachelverzeichnissen zurück; beim zweiten Referenzbuild bleibt
ein leeres temporäres Kachelverzeichnis. Jede Datei ist bytegleich mit ihrer
veröffentlichten Kachel und wird vom Web-Index nicht unter dem temporären Pfad
referenziert. Der ursprüngliche Vergleich brach deshalb bei den zusätzlichen
Pfaden ab. Die Vergleichsauswertung wurde mit ausdrücklicher Validierung und
separater Erfassung dieser temporären Pfade fortgesetzt; die vier Zeit- und
RSS-Messungen wurden unverändert übernommen. Je drei separate Aufrufe des
unveränderten Kachelschreibers mit altem und neuem Worker hinterlassen keine
Reste. Die Ursache der beobachteten Reste ist ungeklärt; diese Messung belegt
keine durchgehend rückstandsfreie Bereinigung temporärer Verzeichnisse.

Die Tests vergleichen Schema 52, 83 und 84 mit Python bytegenau, auch für
zufällige Floats, negative Null, beliebig große Ganzzahlen, Unicode/Escapes,
optionale Zeilenumbrüche und doppelte konvertierte Schlüssel. Ein Test verbietet
explizit den Aufruf von `ordered()` im neuen Publikationspfad. Fehlerhafte
JSON-Texte, Zahlenüberlauf, ungültige Unicode-Surrogate, beschädigte Antworten
und verspätete Fehler erhalten bestehende Dateien. Native Modell- und
Regional-Fixtures bleiben Bestandteil der gezielten Prüfung.

Die vollständigen Rohdaten, Hashes und der Sampler stehen im
[Nachweis](migration-proofs/niedersachsen-native-raw-publication-json-20261017.json).
Die Messung umfasst drei ausgewählte Flüsse, nicht alle Kataloggewässer oder
Deutschland. Zwei Läufe pro Stand in einer Umgebung belegen keine allgemeine
Skalierung. Prozessbaum-RSS wird alle 50 ms abgetastet; gemeinsame Seiten
können mehrfach zählen und kurze Spitzen fehlen.

## Folgeuntersuchung zur Bereinigung

Die [Kachel-Diagnose](native-tile-cleanup.md) grenzt die beobachteten Reste auf
einen sporadischen Effekt im Arbeitsverzeichnis dieser Ausführungsumgebung
ein. Derselbe produktive Code liefert unter `/tmp` einen vollständigen sauberen
Regional-Build mit 475 bytegleichen veröffentlichten Dateien. Die genaue
Ursache bleibt offen; ein Werkzeug ermöglicht den Vergleich mehrerer
Ausgabeorte und spätere Prüfungen im selben JSON-Bericht.
