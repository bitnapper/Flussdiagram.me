# Gebietsindex direkt aus PBF

Der native Regional-CLI lädt die Grenzgeometrie jetzt im Worker. Bei
`--regional-backend native --model-backend native` und automatischer oder
expliziter Rust-Gebietszuordnung entfällt der Python-Grenzdatensatz vollständig.
`area_index_pbf` (Schema 103) überträgt nur PBF-Pfade, osmium-Kommando und die
exakte GEOS-Laufzeit. Schema 102 fragt die gehaltenen Polygone anschließend ab.

Rust verwendet denselben separaten osmium-Filter
`wr/boundary=administrative,national_park,protected_area`. Der bestehende native
PBF-Importer erhält Objekt- und Dateireihenfolge sowie die Regeln für
überlappende Extrakte. Er bewegt die normalisierten Datensätze direkt in die
Polygonkonstruktion, ohne den vollständigen Geometriedatensatz als JSON-Value
oder IPC-Paket aufzubauen. Nach dem Aufbau werden die Rohdaten freigegeben.
Der bestehende GEOS-Kontextthread, die Polygonregeln und die Query-Implementierung
werden wiederverwendet.

Python erhält nur das kompakte Gebietsmanifest. Es prüft dessen Felder, Typen,
Kategorien und eindeutige Identitäten; weitere Antworten werden gegen dieses
unveränderliche Manifest geprüft. Das ist keine unabhängige Python-Prüfung der
PBF-Quelldaten. Dafür bleibt `--areas-backend compare` verfügbar: Es lädt die
Python-Grenzdaten und verwendet weiterhin den Schema-101-Vergleichspfad.
Auch `--areas-backend python`, direkte Dataset-Aufrufer und freie Schema-44-
Aufrufe behalten ihre bisherigen Pfade. Öffentliche Feldreihenfolge und
veränderbare Metadatenobjekte bleiben erhalten.

Die Reservierung bleibt **2 MiB plus 16-fache serialisierte Quellgröße**.
Der Worker zählt die Serialisierung der typisierten Eingabe ohne JSON-Puffer.
Er prüft die Mindestreservierung vor dem Import und die vollständige Schätzung
vor GEOS-Aufbau/Threadstart. Wie beim nativen Datensatzimport ist der temporäre
PBF-Import nicht durch eine harte RSS-Grenze begrenzt. Import-/GEOS-Fehler
veröffentlichen weder Handle noch Buchung. Drop wartet auf die Freigabe von
Polygonen, Kontext und Thread. Native Regionaldaten werden vorher freigegeben.

Neu bauen und wie bisher starten:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
riverfahrplan-regional-build --pbf-input region.osm.pbf --output output \
  --regional-backend native --model-backend native --structural-qa-backend rust \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --native-cache-mib 6144 --native-model-batch-size 4 --native-model-workers 2 --jobs 1
```

Die Koordinatenbildung, einzelne Gebietsabfragen, Dateianreicherung und globale
Nachbereitung werden weiterhin durch Python orchestriert. Der Index verwendet
weiter die bisherigen Bounding-Box-Prüfungen, keinen neuen STRtree.
