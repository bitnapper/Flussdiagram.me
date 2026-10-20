# Native Veröffentlichungsmetadaten und QA-Provenienz

Schema 123 ergänzt den nativen Modell-Batch um `prepare_metadata` und pro Job
`publication.metadata_output_path`. Voraussetzung sind Graph, vorbereitete QA
und Veröffentlichungs-Records; GeoJSON ist unabhängig davon optional. Der
Python-Treiber aktiviert den neuen Pfad in der vollständig vorbereiteten nativen
PBF-Veröffentlichung. Der private Kontrollschalter `_prepared_batch_metadata`
erlaubt den Vergleich mit dem bisherigen Metadatenpfad. Andere Batch-Schemata,
Referenz-, Fallback- und zurückgestellte Fälle behalten ihre bisherigen Wege.

## Native Vorbereitung

Nach Modell, QA, Records und optionalem GeoJSON schreibt Rust die vollständigen
Veröffentlichungsmetadaten, bevor der ausgewählte native Datensatz freigegeben
wird. Die Metadaten enthalten den bisherigen Modell-Metadatenblock, `osm_objects`
und die öffentlichen `qa_findings`. Objektrollen kommen aus dem vorhandenen
nativen Metadatenplan. Rust bindet die Originaltags aus derselben Quelle an;
fehlende Objekte werden wie bisher ausgelassen. Objektreihenfolge und sortierte
Rollen bleiben unverändert, Tags folgen ihrer ursprünglichen PBF-Schlüsselreihenfolge.

Die JSON-Ausgabe bewahrt die bisherige Feldreihenfolge des Modell-Metadatenblocks
und seiner Diagnosen. Findings erhalten die öffentliche `QaFinding.as_dict`-
Reihenfolge mit ausgelassenen Nullfeldern. Die Details unvollständiger Seitenarme
und unsicherer terminaler Anschlüsse müssen exakt zu einer ursprünglichen
Diagnose passen; jede Übereinstimmung wird nur einmal verbraucht. Der Fallback
für fehlende/leer vorhandene `relation_ids` sowie die Feldreihenfolge von
Seitennetz-Findings entsprechen dem bisherigen Python-Pfad.

Die Datei wird ausschließlich neu angelegt und vor dem Schreiben gegen
`record_limit_bytes` geprüft. Bestehende Dateien und Symlinks werden nicht
überschrieben. Schreibfehler entfernen nur die selbst angelegte Datei. Fehler
bei späterer Ergebnisübernahme räumen Metadaten, Records und GeoJSON auch im
parallelen Elternprozess auf. Gehalten werden weiterhin ausschließlich Modell
und Graph; es gibt keinen zusätzlichen Retained-Handle.

## Gebundene Übergabe und Prüfung

`row.metadata` enthält exakt `schema_version: 123`, `key`, `river_id`,
`output_path`, `bytes` und `sha256`. Python liest ausschließlich den eigenen
Stagingpfad innerhalb der Sitzungslimitierung und prüft Bindungen, exakte Größe,
Hash sowie kanonisches UTF-8-JSON. OSM-Identitäten, Rollen und Originaltags
einschließlich Schlüsselreihenfolge werden gegen die kompakte Quellsicht geprüft.
Der vorhandene Finding-Decoder prüft die vorbereitete QA gegen die Diagnosesicht
der nativen Metadatendatei; dafür benötigt er kein rekonstruiertes RiverModel.
Die öffentlichen Findings müssen mit der Datei übereinstimmen.

Der normale neue Pfad verwendet weder `model_metadata_plan` noch die bisherige
Python-Anbindung der Tags und Modell-QA-Adapter in `pipeline.process`. Compare
behält die unabhängige Metadaten-/QA-Berechnung sowie den Bytevergleich der
vollständigen Metadaten. Ungültige Dateien führen zu einem Fehler ohne
Fallback-RPC, bevor neue River-JSON-, GeoJSON- oder SVG-Ausgaben geschrieben
werden. Erfolgreiche spätere Jobs bleiben nutzbar; alle bereits bestätigten
Modell-Handles werden auch bei einem beschädigten ersten Auftrag freigegeben.

## Verbleibende Grenze

Schema 87 überträgt weiterhin das vollständige Modell, das Python für andere
Publikationsschritte rekonstruiert. Python prüft weiterhin die Quellprovenienz,
stellt Findings für Meldungen bereit und hält die kompakte OSM-Sicht vor.
Der JSON-Dateischreiber überträgt die validierten Metadaten derzeit weiterhin
an Rust. Die direkte Wiederverwendung dieser Datei beim nativen Schreiben und
eine kompakte Modellprojektion sind die nächsten zusammenhängenden Schritte.
Aus dieser Vorbereitung allein wird kein Laufzeit- oder RSS-Gewinn abgeleitet.

## Abnahme vom 20. Oktober 2026

120 gezielte Python-Tests, darunter 47 neue Prüfungen, und die vollständige Suite
mit 12.260 Tests bestanden (394,56 s, Rust-Worker und osmium aktiviert). Außerdem
bestanden 83 Rust-Tests, Formatprüfung, Clippy für alle Targets mit `-D warnings`
und der Wheel-Smoke-Test außerhalb des Quellverzeichnisses. Kommandos und
Quell-/Binärhashes stehen im [Prüfbeleg](migration-proofs/native-publication-metadata-validation-20261020.json).

Der [Fixture-Beleg](migration-proofs/native-publication-metadata-fixture-20261020.json)
vergleicht vier vollständige Builds mit derselben Binärdatei: je einen frischen
und einen warmen Lauf für bisherigen und neuen Pfad, mit zwei Gewässern,
Originaltags in nicht alphabetischer Reihenfolge, zwei nativen Workern und
Standalone-SVGs. 299 öffentliche Dateien, QA und Cachezustände stimmen überein;
beide warmen Läufe verwenden beide Gewässer wieder. Alle gehaltenen Zustände
bleiben unverändert. Zwei Metadatenplan-RPCs (381 Request- und 919 Response-Byte
ohne äußeres Worker-Envelope) entfallen; stattdessen werden zwei gebundene Dateien
mit zusammen 3.263 Byte geprüft. Das ist ein Funktions- und Übergabebeleg auf
Fixtures, keine Aussage über Netto-Datenmenge, regionale Laufzeit oder RAM.
