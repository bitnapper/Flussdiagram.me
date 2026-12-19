# Direkte Flussausschnitte zwischen Rust-Workern

Nach der Prozessparallelisierung aus #446 entfällt der erneute Python-JSON-
Import der Flussdaten in den Modellworker. Die CLI-Optionen bleiben gleich;
der Rust-Worker muss mit dem neuen Quellstand neu gebaut werden:

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Bei `--regional-backend native --model-backend native --jobs N` mit mehr
als einem effektiven Job schreibt der Regionalworker die bereits ausgewählte
Teilmenge direkt in eine temporäre Datei. Der Flussworker liest sie selbst
und verwendet das gehaltene Dataset für alle Modellstufen. Weder ein
zusätzlicher PBF-Import noch ein erneuter Aufbau des OSM-Importpakets in
Python oder eine zweite Namensnormalisierung sind nötig. Der serielle
Pfad behält seine direkt gehaltene Teilmenge ohne Dateitransfer.

Python benötigt weiterhin OSM-Objekte für Fingerprints, Metadaten, QA und
Ausgabeadapter; diese Teilmengen werden weiterhin an die Prozesse gepickelt.
Der Schritt entfernt diese Python-Adapter und ihre Materialisierung nicht.
Auch eine gemeinsame, nebenläufig genutzte native Region entsteht dadurch
noch nicht.

## Format, Besitz und Grenzen

Die Datei ist ein internes JSON-Format `flussdiagramme-native-subset`, Version
1, für die kurzlebige Übergabe zwischen Workern desselben Builds. Rust
serialisiert geordnete Nodes mit Tags, Ways mit bereits normalisiertem
`name_key` und Relations mit unveränderter Memberreihenfolge. Die Koordinaten
werden nicht auf PBF-Präzision quantisiert. Die ursprüngliche Tagreihenfolge
für veröffentlichte Metadaten bleibt in den vorhandenen Python-Adapterdaten;
sie wird für die native Modellberechnung nicht erneut übertragen.

Der Export leiht Tags und Objektdaten aus der gehaltenen Region, statt eine
zweite native Teilmenge zu klonen. Er verändert weder Quelle noch Index.
Die zuletzt ausgewählte Teilmenge wird wiederverwendet, ohne die regionale
Auswahl erneut auszuführen. Nur deren ID-Listen bleiben bis zur nächsten
Auswahl beziehungsweise zur Freigabe gehalten.

Die Dateien liegen in einem privaten `TemporaryDirectory`, üblicherweise
unter dem System-Tempverzeichnis (`TMPDIR`). Rust schreibt zuerst eine
temporäre Datei mit restriktiven Berechtigungen und stellt sie nach
erfolgreichem Flush ohne Überschreiben eines vorhandenen Ziels bereit.
Ein fehlgeschlagener Export hinterlässt keine halbe Zieldatei. Pro
ausstehendem Job existiert höchstens eine bereitgestellte Transferdatei;
nach dessen Abschluss oder fehlgeschlagener Übergabe wird sie entfernt.
Nach dem Poolende wird das Verzeichnis auch bei Ausnahmen bereinigt.
Cache-Treffer erzeugen weder Datei noch Flussworker.

Exportdateien sind auf 512 MiB begrenzt. Der Import verwendet zusätzlich die
bisherige Anfragegrößenregel des Workers: mindestens 16 MiB, höchstens
512 MiB, ansonsten dessen Budgetwert. Er erwartet eine reguläre Datei,
lehnt Symlinks, falsche Versionen, unbekannte Felder, doppelte Objekt-IDs
und beschädigtes JSON ab. Die Datenhaltung wird erst nach erfolgreicher
Prüfung und Budgetprüfung ersetzt; fremde Werte und bisherige Handles
bleiben bei Ablehnung erhalten. Fehlende OSM-Referenzen bleiben wie bisher
zulässig, damit unvollständige regionale Ausschnitte weiter diagnostiziert
werden können.

Diese Dateigrenzen und das geschätzte Retained-Budget sind keine Begrenzung
des gesamten RSS. Temporäre Allokationen und Python-Prozesse kommen hinzu.
Der Dateitransfer benötigt temporären Speicherplatz und hängt von dessen
Geschwindigkeit ab. Ein älterer Worker meldet die unbekannte Operation;
es gibt keinen stillen Rückfall zum bisherigen Import.

## Messwerte und Prüfung

Die Exportzeit und Dateigröße stehen je Fluss unter
`preparation_phase_seconds.native_subset_export_seconds` und
`native_subset_transfer_bytes`. Die Lese-/Importzeit steht unter
`phase_seconds.native_subset_import_seconds`. Die reine Modellkomposition
enthält dafür keinen `model_stages_seconds.native_import_seconds` mehr.

Die Tests prüfen echte Worker und Spawn-Prozesse, Bytegleichheit serieller
und paralleler Artefakte, Graphgleichheit nach Dateitransfer, Unicode,
Namensnormalisierung und exakte Gleitkommawerte. Hinzu kommen Cache-Treffer,
relative Pfade nach Verzeichniswechsel, bestehende Zieldateien, kaputte
Pakete, Duplikate, Byte-/Retained-Grenzen sowie Bereinigung bei Render-,
Publikations- und Submitfehlern. Fremde Sessionwerte bleiben dabei nutzbar.

304 gezielte Python-Tests sind abgedeckt: 303 im breiten gezielten Lauf,
danach 30 direkt betroffene Tests mit finalem Release-Worker einschließlich
eines zusätzlichen Pfadtests. 45 Rust-Tests, rustfmt und All-target-Clippy
mit `-D warnings` bestehen. Die gesamte Python-Suite wurde nicht erneut
ausgeführt; neue Abhängigkeiten sind nicht erforderlich.

## Echter Vergleich mit zwei parallelen Jobs

Vier frische Builds derselben Niedersachsen-PBF vom 15.10.2026, Metro,
Elbe/Oker/Mühlengraben, Reihenfolge vorher/nachher/nachher/vorher. Jeder
Build rendert drei Diagramme ohne Fehler oder Wiederverwendung und erstellt
einen Katalog mit 12.089 Gewässern. Es liefen keine weiteren Builds oder Tests
gleichzeitig; kein Speicherschutz wurde ausgelöst.

| Stand | CLI-Zeit, Lauf 1 / 2 | Flussphase, Lauf 1 / 2 | Prozessbaum-Peak-RSS, Lauf 1 / 2 |
| --- | ---: | ---: | ---: |
| #446, Python-Importpaket | 68,52 / 67,45 s | 22,68 / 22,08 s | 4,311 / 4,293 GiB |
| Direkte native Datei | 70,42 / 68,91 s | 23,72 / 23,41 s | 4,290 / 4,248 GiB |

Die Summe der gemessenen Importoperationen vorher beträgt im Mittel 1,93 s.
Die Summe aus nativem Export und nativem Import nachher beträgt 0,70 s,
also rund 64 % weniger. Diese Summen sind kein Maß für die kritische
Pfadlänge des parallelen Builds. Die gesamte CLI-Zeit steigt in diesen
Läufen von durchschnittlich 67,98 auf 69,67 s (rund 2,5 %); ein Gewinn für
den Gesamtbuild wird ausdrücklich nicht behauptet. Auch die Flussphase
enthält die Übertragung der Publikationsdaten und ist hier insgesamt länger.
Der isolierte Transfergewinn ist damit kein Nachweis eines schnelleren
Regionalbuilds. Zwei Läufe je Version auf einer Maschine erlauben keine
allgemeine Aussage über eine Regression oder Skalierung.

Die Transferdateien haben hier 32.551.076 Byte (Elbe), 7.088.948 Byte (Oker)
und 318.120 Byte (Mühlengraben). Regionalworker und zwei Flussworker werden
in allen akzeptierten Läufen gleichzeitig beobachtet. Alle 475
veröffentlichten Dateien sind über alle vier Builds bytegleich. Fachliche
Berichtsfelder stimmen ebenfalls überein; Backendfingerabdrücke und die
langsamste Phase samt Zeit sind ausgenommen. Zeit-/Buildberichte und
Render-Cachezustände sind vom Dateivergleich ausgenommen.

Zur gesicherten Python-Referenz stimmen 474 Dateien überein. Die verbleibende
Datei ist das inzwischen in `main` aktualisierte Impressum; alle vier Builds
entsprechen dort dem zuvor bereits geprüften aktuellen Stand. Drei Diagramme
sind keine Abnahme aller 12.089 Kataloggewässer. RSS wird alle 50 ms über
den gesamten Prozessbaum abgetastet; gemeinsame Seiten können mehrfach zählen
und kurze Spitzen fehlen.

Hashes, Rohmesswerte, Artefaktvergleich und Sampler:
[Nachweis](migration-proofs/niedersachsen-native-subset-transfer-20261017.json).
Ein erster Kalibrierlauf zählte den umbenannten alten Worker nicht; er ist
vollständig aus diesem Vergleich ausgeschlossen. Alle vier akzeptierten
Läufe wurden mit korrigierter Erkennung neu ausgeführt.
