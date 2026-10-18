# Gehaltenes Modell auch für regionale Standalone-SVGs

Bei `--standalone-svg` verwendet der native Regionalbatch jetzt denselben
gehaltenen Modellschlüssel für die primäre Website-SVG und die zusätzliche
Standalone-SVG. Beide Exporte nutzen Schema 96. Der bisherige erneute Versand
des vollständigen Modells mit Schema 95 entfällt auch für die Zusatzdatei.
Schema 96 aus der vorigen Stufe genügt; es gibt kein neues Rust-Protokoll.

Der vorhandene Batch-Besitzer gibt den Modellschlüssel weiterhin erst nach dem
vollständigen Rücklauf der Flussverarbeitung frei. Die Standalone-Datei entsteht
somit innerhalb derselben Lebensdauer wie die primäre Datei. Fehler werden wie
bisher als Fehler dieses Flusses gemeldet; andere Flüsse können weiterlaufen,
alle batch-eigenen Modelle werden freigegeben und fremde Handles bleiben erhalten.
Cachetreffer exportieren keine SVG erneut.

Datei-/Planprüfung, Compare und atomare Veröffentlichung jeder einzelnen Datei
werden wiederverwendet. Das ist keine gemeinsame Transaktion beider SVGs.
Python-Rendering und freie native SVG-Aufrufe ohne gehaltenen Modellschlüssel
bleiben verfügbar. Layout, Stylesheet, Optionen, Kilometerabfragen, Objekt-Token
und vollständige Planantworten werden weiterhin übertragen.

Die Tests vergleichen beide Varianten bytegenau mit dem bisherigen gemischten
Pfad für alle drei Layouts, beide Skalierungen und ein/zwei Modellworker. Sie
sperren freie SVG-Aufrufe, prüfen denselben Schlüssel für beide Varianten und
einmaligen Drop danach sowie Cleanup bei Standalone-Fehlern und Cachetreffern.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF und exakt dasselbe
Release-Binary wie der vorherige Schema-96-Nachweis. Je vier Flüsse pro Batch,
zwei native Modellthreads, ein Python-Buildjob, `--standalone-svg`, keine
nebenläufigen Tests oder Builds. Ein neuer Rust-Build war nicht nötig.

Der kontrollierte Referenzlauf verwendet Schema 96 für primäre SVGs und
Schema 95 mit erneutem Modellversand für Standalone-SVGs. Der zweite Lauf
verwendet Schema 96 für beide. Beide prüfen Plan und Datei und veröffentlichen
jede Datei atomar. Es gibt in beiden Läufen insgesamt 16 Fluss-SVG-Aufrufe.

| Messgröße, beide SVG-Varianten zusammen | Gemischter Pfad | Beide aus gehaltenem Modell |
| --- | ---: | ---: |
| Anfrageframes | 1.626.202 Byte | 214.028 Byte |
| Antwortframes einschließlich Plan | 6.105.588 Byte | 6.105.356 Byte |
| Beide Richtungen zusammen | 7.731.790 Byte | 6.319.384 Byte |
| CLI-Wallzeit | 95,401 s | 92,585 s |
| Summe primärer und Standalone-SVG-Phasen | 1,328 s | 1,217 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,119 GiB | 4,117 GiB |
| Öffentliche Dateien | 648 | 648 |

Allein die Standalone-Anfrageframes sinken um **92,951 %**,
der Standalone-Verkehr beider Richtungen um **30,891 %**.
Für beide SVG-Varianten zusammen sinken die Anfrageframes um
**86,839 %** und der gesamte Fluss-SVG-Verkehr um
**1.412.406 Byte / 18,268 %**.
Enthalten sind tatsächliche Hüllen und Zeilenenden aller 16 Fluss-SVG-Aufrufe,
Planantworten und Dateibestätigungen. Gemessen wird SVG, nicht der gesamte IPC; radiale Gebietsdiagramme werden nicht mitgezählt.
Ein Messpaar belegt keine allgemeine Beschleunigung oder Skalierung.

Alle **648 öffentlichen Dateien** stimmen zwischen beiden Läufen
bytegenau überein. Die acht primären SVGs, acht Fluss-GeoJSONs und acht
Modell-JSONs stimmen außerdem mit dem vorherigen Nachweis überein. Dieser hatte
Standalone-SVGs deaktiviert; seine gesamte Website wird deshalb nicht als
gleiche Auswahl behandelt. Die neuen Buildberichte sind nach Entfernung von
lediglich `slowest_phase` gleich. Acht Flüsse werden ohne Cachetreffer,
Batchfehler, Speicherwächter-Eingriff oder übriggebliebenes Staging veröffentlicht.
Beide Läufe verwenden je einen Rust-Prozess, vier Modellthreadstarts und
höchstens zwei aktive Modellworker; danach bleiben keine Worker übrig.
RSS wird alle 50 ms abgetastet und kann gemeinsame Seiten mehrfach zählen.
Die Abnahme umfasst acht ausgewählte Flüsse, nicht den ganzen Katalog oder
Deutschland.

Validierung: **492 verschiedene gezielte Python-Prüffälle**, **64 Rust-Tests**,
`cargo fmt --check` und Clippy `--all-targets -- -D warnings` bestanden. Die
komplette Python-Suite wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-retained-standalone-svg-20261018.json)
enthält Messskripte, Quell-/PBF-/Binary-Hashes, Framegrößen beider Varianten und
Richtungen je Fluss, Artefakthashes, Buildmetriken und Messgrenzen.
