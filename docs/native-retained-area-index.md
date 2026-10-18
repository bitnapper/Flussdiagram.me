# Gehaltene GEOS-Gebietsindizes

Bei einer aufrufereigenen `RustWorkerSession` erstellt `NativeAreaIndex` nun
mit Schema 101 (`area_index`) einen nativen Index. Die Schema-44-Quelldaten
werden einmal übertragen und ihre GEOS-Polygone einmal zusammengesetzt.
Schema 102 (`area_query`) überträgt anschließend nur Indexschlüssel, Modus und
Koordinaten. Schnittlängen, Randtreffer, Löcher, Kategorien, Sortierung und die
Referenzprüfung verwenden dieselben Regeln wie der freie Schema-44-Adapter.
Dieser bleibt für eigenständige Prozessaufrufe verfügbar. Bei
`--model-backend native` wird die Gebietszuordnung nun standardmäßig mit Rust
ausgeführt; der bisherige Python-Modellpfad behält Python-Gebiete als Standard.
`--areas-backend python|rust|compare` kann die Auswahl ausdrücklich überschreiben.
Der aufgelöste Backendwert geht in Cache-Fingerprints ein.

Der Index besitzt einen eigenen Ausführungsthread. Er erzeugt, verwendet und
zerstört den GEOS-Kontext und alle daran gebundenen Polygone auf diesem Thread.
Nur eigene Eingabedaten, Koordinaten und JSON-Ergebnisse überqueren die
Threadgrenze. Es gibt keine Lebensdauer-Casts oder neuen `unsafe`-Blöcke.
Nach der Konstruktion werden die nativen Rohdaten und die Python-Geometrie-
Pakete freigegeben; Python behält die für Antwortprüfungen nötigen Tag-Snapshots
und die öffentlichen Gebietsdatensätze. Compare behält zusätzlich seine
Python-Geometriereferenz. Ergebnisobjektidentitäten bleiben erhalten.

Das gemeinsame Workerbudget reserviert vor Threadstart und GEOS-Aufbau
**2 MiB plus das 16-Fache der serialisierten Anfragegröße**. Diese konservative
logische Schätzung wird neben JSON-, Datensatz- und Regionalindexbuchungen bei
allen Zulassungen sowie parallelen Modell-Lanes berücksichtigt. Sie ist keine
Messung oder harte Obergrenze für GEOS-Allokationen oder Prozess-RSS.
Statistiken melden `retained_area_indices` und
`retained_area_index_estimated_bytes`. Frische Schlüssel sind erforderlich;
JSON, Datensätze und Batch-Ziele können einen Gebietsindex nicht überschreiben.
Fehlerhafte Initialisierung veröffentlicht weder Handle noch Budgetbuchung.

`close()` und der Kontextmanager entfernen nur den eigenen Schlüssel. Der
Worker wartet vor der Bestätigung des Drops auf die Thread-/GEOS-Freigabe.
Die Regionalpipeline schließt den Index in `finally`, auch bei fehlgeschlagener
Gebietsveröffentlichung. Beim normalen Workerende werden verbleibende Indizes
ebenfalls zerstört. Der Python-Destruktor versucht die Freigabe bestmöglich;
explizites Schließen ist für längere aufrufereigene Sessions vorzuziehen.
Native Region und Batch-Modelle werden weiterhin vor der Gebietsstufe freigegeben.

Die Gebietsabfragen, Koordinatenbildung und globale Orchestrierung bleiben in
Python. Für die endgültigen Tests werden weiterhin alle Flussdateien gelesen;
die Schema-99/100-Dateiansicht und blockweise Hashkontrolle bleiben bestehen.
Der Index verwendet die bisherigen Polygon-/Bounding-Box-Prüfungen; ein neuer
STRtree ist nicht Teil dieses Schritts. Worker für Schema 101/102 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
