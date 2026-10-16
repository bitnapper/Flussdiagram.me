# Transfers aus gehaltenem Modellzustand

`dataset_model_transfers(dataset_key, model_key, save_as=...)` setzt einen
gehaltenen Modellanfang mit der Erkennung gerichteter Transfers fort. Der Aufruf
liefert ausschließlich ein Handle. `transfer_branches`, `transfer_way_ids` und
`river_name` sind einzeln über JSON-Pointer lesbar. Er kann auch nach der
Passage-/Ereignis- und Endpunktkomposition ausgeführt werden; vorhandene Felder
bleiben erhalten. Das Ausgangshandle wird nur bei explizit gleichem Ziel ersetzt.

Datensatz, Graphvorbereitung, Komponentenansichten und Fachpakete bleiben im
Rust-Prozess. Die bestehende native Transfererkennung übernimmt Richtung,
Endpunktkontakte, Metadaten, repräsentative Wege und verbrauchte Ways. Python
übergibt nur Handles sowie die versionierte Laufzeit- und Summationskonvention.
Transferdatensätze enthalten die Felder des bestehenden nativen Transferkernels;
noch nicht gesetzte optionale RiverBranch-Felder verwenden beim Dekodieren die
bisherigen Modellvorgaben.

Die beobachtbare CPython-Reihenfolge wird nativ nachgebildet: Kopieren,
Differenz und Vereinigung von Integer-ID-Sets einschließlich Kollisionen,
Tabellenvergrößerungen und Löschmarkierungen. Das erhält auch die bisherige
Namensersatzwahl. Komponentenansichten berücksichtigen die NetworkX-Filterregel
für kleine Knotenmengen. Ein unbekannter Ordnungsvertrag wird abgelehnt.
Bestehende Datensatzrevisionen verhindern Fortsetzungen mit ersetzten Importen;
fachliche Fehler oder Speicherkollisionen erhalten das vorherige Zielhandle.

Die Tests vergleichen vollständige Transferfelder, Richtung, Reihenfolge,
Kilometer, Metadaten und verbrauchte Ways mit Python. Sie sperren während der
nativen Komposition Python-Transferadapter/-algorithmen. Fälle mit gleich langen
Alternativen, kollidierenden Way-IDs, mehrfachen Mitgliedern, mehreren
Komponenten, fehlenden Knoten, Rückläufen und Druckleitungen sind enthalten.
Sechs Referenz-PBFs prüfen die Komposition nach Features und Endpunkten sowie
die Erhaltung bereits berechneter Felder. Rust-Tests sichern zusätzliche
Integer-Set-Operationen mit negativen IDs und Hashkollisionen ab.

Dies ist eine weitere Modellstufe, noch kein vollständiger nativer
Gesamttreiber. Seitenlaufmontage, Quellbildung/Spenderentscheidungen,
Modellfinalisierung und Regional-/CLI-Orchestrierung bleiben offen. Python bleibt
Standard. Interne JSON-Pakete und Kopien bestehen weiter; keine Leistungszusage,
harte RSS-Grenze oder Abnahme mit großen realen PBFs.

## Prüfstand

8,995 vollständige Python-/Integrationstests mit Debug-Worker und osmium;
409 gezielte Transfer-/Modell-/Hauptpfad-/Workerfälle mit frischem Release-Worker;
34 Rust-Tests, rustfmt, Clippy mit `-D warnings` für alle Targets und der
installierte Wheel-Smoketest bestehen. 512 Ordnungsvergleiche mit CPython
bis 80.000 IDs sind identisch. Der Nachweis steht unter
`migration-proofs/native-model-transfers-reference-20261016.json`.

GitHub-CI scheitert weiterhin vor Runnerzuweisung: alle fünf Jobs haben
`runner_id=0` und keine ausgeführten Schritte. Die Ursache ist aus den
Jobdaten nicht bestimmbar. Lokale Prüfungen ersetzen keine erfolgreiche CI.
