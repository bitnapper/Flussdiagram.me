# Zweigmontage aus gehaltenem Modellzustand

`dataset_model_branches(dataset_key, model_key, save_as=...)` setzt die
Komposition nach Features, Endpunktanschlüssen, Transfers und Seitennetzen fort.
Der Aufruf liefert ausschließlich ein Handle. `branches` enthält vollständige
RiverBranch-Felder einschließlich Seitenereignissen und Seitenzuflüssen.
`suppressed_mouth_way_ids`, `incomplete_side_stream_paths` und
`underground_main_sections` bleiben ebenfalls im Worker abrufbar.

Rust führt Seitennetze und Transfers zusammen, verwirft unbewiesene
Terminal-Elternzweige und ermittelt Untergrundabschnitte. Danach folgen direkte
Hauptlaufzweige, intrinsische Untergrundkennzeichen sowie die Montage von
Punktereignissen, Wasserflächenpassagen, Strukturereignissen, Querungen und
Seitenzuflüssen auf Haupt- und Alternativrouten. Die vorhandenen nativen
Fachkerne erhalten weiterhin die bisherigen Ordnungs-, Summations- und
Laufzeitverträge. Python übergibt Handles und deklarative Regeln; keine
Datensatz-/Graphpakete oder geometrischen Ergebnisse.

Der Untergrundnachweis prüft zuerst den einzelnen Way und dann gegebenenfalls
die Relationskomponenten. Die Auswahlpakete enthalten nur die benötigten Ways,
Relationen und Knoten; Way- und Relationsergebnisse werden getrennt je Montage
zwischengespeichert. Komponenten summieren Kanten in der bisherigen
NetworkX-/Integer-Set-Reihenfolge, auch an exakten Schwellwerten.

Die Seitengeometrie bereitet Datensatzansichten einmal je Montage vor. Ein
Bounds-Filter beschränkt Wasserflächenkandidaten; Relationsmitglieder werden
weiterhin global unterdrückt. Polygonlöcher und geteilte Ringe verwenden die
vorhandene GEOS-Komposition. Wiederbesuchte Routenknoten behalten ihre letzte
Indexposition wie im Python-Dictionary, während geometrische Segmente den
vollständigen Originalpfad enthalten. Der separate Strukturadapter behält
seine bisherigen strikten Eingabeprüfungen. Die interne gehaltene Komposition
prüft wiederholte Pfadsegmente über einen gemeinsamen Kantenindex.

167 neue PBF-Fälle vergleichen die gesamte Zweigliste unmittelbar nach der
Seitenmerkmalsmontage mit dem bisherigen Python-Modell, bevor spätere
Quell-/Spenderentscheidungen sie verändern. Die Prüfungen sperren die
Python-Fachalgorithmen und `GEOD.inv` während der nativen Fortsetzung. Sie
umfassen Referenz-PBFs, direkte Anschlüsse, wiederbesuchte Knoten mit
Strukturen/Polygonen/Querungen, Kanalvarianten, Punkte und Alternativrouten,
Relationsuntergrund, exakte Schwellwerte, Polygonlöcher/geteilte Ringe,
Pfadgrenzen, 20 Zufallsgraphen sowie fehlerhafte Konfigurationen und Handles.
Wiederholung, unveränderte Eingabehandles und ersetzte Datensatzrevisionen
werden ebenfalls geprüft.

Python bleibt Standard; der normale Gesamttreiber nutzt weiterhin seine
bisherigen Adapter. Quellenbildung, Spenderentscheidungen, finale Modell-
und Regional-/CLI-Komposition bleiben weitere Stufen. Interne JSON-Kopien
bestehen weiter. Keine Leistungszusage, harte RSS-Grenze oder abgeschlossene
Abnahme mit großen realen PBFs.

## Prüfstand

9.246 vollständige Python-/Integrationstests mit frischem Debug-Worker und
osmium sowie 1.064 gezielte Tests mit frischem Release-Worker bestehen.
35 Rust-Tests, rustfmt und Clippy mit `-D warnings` für alle Targets bestehen
ebenfalls. Ein separat installiertes Wheel prüft die gesamte Verkettung bis zur
Zweigmontage mit Seitenereignissen, Alternativroute und unterirdischem
Seitenzufluss sowohl mit Debug- als auch Release-Worker.

Der Quellnachweis steht unter
`migration-proofs/native-model-branches-reference-20261016.json`.
GitHub-CI scheitert erneut vor Runnerzuweisung: Im Lauf 38871175390 haben
alle fünf Jobs `runner_id=0` und keine ausgeführten Schritte. Die Ursache ist
aus diesen Jobdaten nicht bestimmbar. Lokale Prüfungen ersetzen keine
erfolgreiche GitHub-CI; der PR bleibt Draft.
