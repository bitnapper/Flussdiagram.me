# Öffentlicher nativer Modelleinstieg

`--model-backend native --rust-command /pfad/zum/worker` wählt die vollständige
gehaltene Modellkomposition in Einzel-CLI und Regional-Build. `python` bleibt
Standard. `rust` und `compare` behalten ihre Fachadapter mit Python-Orchestrierung.
Metadaten, QA, GeoJSON, Modell-JSON und SVG verwenden im neuen Modus die
vorhandenen Rust-Adapter; explizite Python-API-Overrides bleiben erhalten.

`native_model.build_native_river_model(dataset, river_id, rust_command=...,
way_river_ids=...)` übergibt einen erworbenen OsmDataset einmal an den Worker
und liefert ein RiverModel. Der Import erhält Objektreihenfolge, Tags und volle
Koordinatengenauigkeit ohne PBF-Quantisierung. Namensnormalisierung, Graph und
sämtliche hydrologischen Entscheidungen laufen nativ. Zwischen den acht
Modellstufen werden nur gehaltene Handles weitergereicht. Python steuert
Aufrufe, Laufzeiten und die Wiederherstellung neutraler Datensätze.

`native_model.read_native_river_model(paths, river_id, rust_command=...,
osmium_command=...)` importiert PBFs direkt im Worker und erstellt kein
Python-OSM-Dataset. Beide APIs können eine RustWorkerSession wiederverwenden.
Eigene temporäre Datensatz-/Modellhandles werden bei Erfolg und Fehler entfernt;
fremde Handles bleiben erhalten.

Der Pipeline-Nachlauf erhält den nativ erzeugten GraphResult für QA und
Metadaten. Dafür wird der Graph einmal gelesen und als NetworkX-Container
wiederhergestellt. Die reine Modell-API liest nur das fertige Modell.
Deklarative Feldreihenfolgen werden beim Dekodieren wiederhergestellt, damit
JSON-, SVG- und GeoJSON-Exporte bytegleich bleiben.

Der Eingabeimport nutzt den gleichen geschätzten Speicherhaushalt und die
gleichen atomaren Datensatzrevisionen wie der PBF-Import. Fehlerhafte
Importfelder liefern einen synchronisierten Operationsfehler. Ein bestehender
Datensatz wird erst nach Validierung und Budgetprüfung ersetzt. Regional werden
native, rust und python getrennt im Inhaltscache erfasst. Worker-/Laufzeitwechsel
invalidieren ihn weiter. `--resume` bleibt für native Backends gesperrt;
`--incremental` verwendet überprüfbare Inhaltsfingerabdrücke.

Native Laufzeiten stehen als `native_*_seconds` in den Modellstufen sowie als
`native_model_seconds` für die gemeinsame Graph-/Modellberechnung. Die normale
Python-/Fachadapter-Zeiterfassung bleibt erhalten.

Geprüft werden öffentliche Dataset-/PBF-APIs, volle Koordinatenpräzision,
20 Zufallsgraphen, bytegleiche Referenz-/Transfer-/Seitenroutenexporte,
gesperrte Python-Algorithmen, serielle und parallele Regional-Builds,
Cache-Wiederverwendung, CLI-Berechnung und erneutes Rendern, Sitzungsbereinigung
sowie fehlerhafte Importe. Die abschließenden Prüfzahlen werden ergänzt.

Python-Datenbeschaffung, regionale Auswahl und Build-Koordination bestehen
weiter. Interne JSON-Kopien und Rückgaben für den bisherigen Pipeline-Nachlauf
bleiben. Keine Leistungszusage oder harte RSS-Grenze. Die große reale
PBF-/Zeit-/RSS-Abnahme steht aus.
