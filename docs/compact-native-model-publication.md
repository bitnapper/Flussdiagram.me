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
