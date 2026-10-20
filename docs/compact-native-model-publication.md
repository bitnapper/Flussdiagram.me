# Native Veröffentlichung ohne vollständigen Python-Modelltransfer

Der vollständig vorbereitete native PBF-Batch veröffentlicht Gewässer mit einer
kompakten Sicht statt eines rekonstruierten Python-`RiverModel`. Voraussetzung
sind gehaltenes Modell/Graph, vorbereitete QA, Metadaten- und GeoJSON-Datei sowie
native Adapter. Der private Kontrollschalter `_compact_native_publication`
aktiviert diesen Weg; der Profiler bietet `--legacy-model-publication` für den
Vergleich mit derselben Binärdatei und identischen Cachefingerprints.

## Schnittstellen

* Schema 124 von `model_publication` liefert gebundene Fakten: Name, Hauptlauf,
  Endknoten und Länge; Graph-/Objektzähler, nur für Meldungen relevante
  Nebenastdiagnosen und die Identität des Quellgewässers. Ereignisse, Passagen,
  vollständige Nebenäste, Metadaten und Graphstrukturen bleiben in Rust. Der
  Hauptlauf wird weiterhin für die unabhängige GeoJSON-Koordinatenprüfung
  übertragen; die Sicht ist deshalb nicht konstant groß.
* Schema 125 von `model_svg_file` leitet Objektidentitätstokens im gehaltenen,
  Altarm-gefilterten Modell ab. Jeder JSON-Datensatz ist eine eigenständige
  Vorkommensidentität, genau wie nach der bisherigen JSON-/Dataclass-Restaurierung.
  Python sendet weder Modell, Kilometerabfragen noch Ereignis-/Passagentokens.
  Die Antwort und SVG-Inhaltsprüfung entsprechen dem kompakten Dateivertrag 122.
* Schema 126 von `model_json_file` liest die vorbereitete Metadatendatei direkt.
  Schlüssel, Gewässeridentität, Schema 123, Bytegrenze, exakte Größe, SHA-256 und
  kanonisches JSON werden vor dem Schreiben erneut geprüft. Zwischenzeitliche
  Änderungen führen zum Fehler. `metadata_json` wird nicht zurückgesendet.
  Die neue JSON-Dateibestätigung ist zusätzlich an Modellschlüssel und SHA-256
  der erzeugten Datei gebunden.

Keine dieser Operationen legt neue Retained-Handles an oder verändert das
gehaltene Modell. Die bisherige Ordnung und Schreibweise der öffentlichen
Modell-Metadaten bleiben erhalten. Python prüft weiterhin die erzeugte
JSON-Datei einschließlich Identität sowie die GeoJSON-/SVG-Inhalte vor der
atomaren Veröffentlichung; die vollständige JSON-Datei wird dafür noch gelesen
und als JSON dekodiert. Es wird daraus kein Python-RiverModel mehr rekonstruiert.

## Ablauf und Kompatibilität

`pipeline.process` kann intern `compact_native_publication=True` erhalten. Nur
bei vollständig vorbereiteten Daten und ausschließlich nativen Adaptern nutzt
es die neue Sicht. Graph-/Hydrologiezähler, QA-Hinweise und Diagnosemeldungen
bleiben gleich. Der regionale Treiber verwendet die Sicht auch für ein zweites
Standalone-SVG, bevor er den gehaltenen Modellschlüssel wie bisher freigibt.
Die Validierung der Metadaten- und GeoJSON-Provenienz verwendet weiterhin die
kompakten OSM-Records; QA-Objekte bleiben für Meldungen in Python verfügbar.

Compare behält das vollständige Modell und die unabhängigen Referenzprüfungen.
Die bisherigen Schema-87-, 97- und 96/121/122-APIs, freie Modell-/SVG-Aufrufe,
Python-Referenz, Fallbacks und nicht vollständig vorbereitete Fälle bleiben
verfügbar. Der normale `process`-Aufruf ohne den internen Schalter liefert
weiterhin ein RiverModel. Die Produktionsauswahl der Backends wird nicht geändert.

Die neue Sicht ist absichtlich kein Ersatzobjekt mit scheinbar vollständigen
`events`, `branches`, `passages` oder `as_dict`-Attributen. Fehlerhafte Bindungen,
Fakten und Zähler werden abgewiesen; für Dateifehler gibt es keinen automatischen
Rückfall auf die alte Modellübertragung. Bestehende Ausgabedateien bleiben bei
einem fehlgeschlagenen Dateischritt erhalten, Stagingdateien und gehaltene
Batch-Modelle werden nach den bisherigen Besitzregeln freigegeben.

Die historische Metrik `native_model_decode_seconds` misst im neuen Weg das
Lesen/Dekodieren der kompakten Sicht. Sie bedeutet dort keine RiverModel-
Restaurierung. Cachetreffer führen weiterhin keine Modellveröffentlichung aus.

## Abnahme vom 20. Oktober 2026

12.316 Python-Tests bestanden mit Rust-Worker und osmium (355,74 s), außerdem
139 gezielte Prüfungen, 85 Rust-Tests, Formatprüfung, Clippy für alle Targets mit
`-D warnings` und der Wheel-Smoke-Test außerhalb des Quellverzeichnisses.
Die ursprünglichen Schema-87-Tests bleiben erhalten. Neue Prüfungen verbieten
die vollständige Modellantwort und RiverModel-Restaurierung im vorbereiteten
Weg, vergleichen Dateien und Diagnosemeldungen, prüfen Standalone/Cache sowie
geänderte Metadatendateien und beschädigte Bestätigungen.
[Prüfbeleg mit Quell-/Binärhashes](migration-proofs/compact-native-model-validation-20261020.json).

Der [Niedersachsen-Vergleich](migration-proofs/compact-native-model-comparison-20261020.json)
verwendet denselben verifizierten 508.022.013-Byte-PBF, dieselbe 32-Gewässer-
Auswahl, Quellfassung, Binärdatei und Optionen. Je Variante wurden ein frischer
und ein warmer Lauf ausgeführt. 1.056 öffentliche Dateien, 32 Cachezustände und
alle 390 QA-Findings stimmen überein; beide warmen Läufe verwenden alle 32
Gewässer wieder. Alle vier Messspuren sind hashgeprüft, alle Worker beendet,
die Retained-Zähler vor Manifest und Shutdown null, ohne ausgelösten Speicherwächter.

| Übergabe im frischen Lauf | Bisher | Kompakte Veröffentlichung |
| --- | ---: | ---: |
| `model_publication`, Antwortframes | 3.032.420 B | 362.877 B |
| `model_json_file`, Requestframes | 1.366.979 B | 20.245 B |
| `model_svg_file`, Requestframes | 215.283 B | 208.449 B |

Die jeweils 32 RPCs bleiben bestehen; die Nutzlast wird kleiner. Die getrennten
Dateien bleiben Bestandteil der Übergabe und sind in diesen Framezahlen nicht
enthalten. Die Messspuren stehen vollständig in
[Kontrolle](migration-proofs/compact-native-model-control-20261020.json) und
[neuem Pfad](migration-proofs/compact-native-model-native-20261020.json).

Ein Laufzeit- oder RAM-Gewinn ist damit **nicht belegt**: frisch 86,719 → 98,084 s,
warm 47,005 → 47,731 s; frischer Prozessbaum-RSS etwa 3,605 → 3,603 GB. In diesem
Einzelpaar liegt ein großer Teil der Zeitdifferenz im Modell-Batch (37,625 →
45,394 s), dessen Implementierung zwischen beiden Varianten gleich ist. Aus
dem Einzelpaar lässt sich die Ursache nicht zuordnen. Warme Läufe verwenden
den geänderten Publikationsweg nicht. Die Messung ist eine Diagnose auf einer
Auswahl, keine statistische oder vollständige Harz-/Deutschland-Abnahme.
