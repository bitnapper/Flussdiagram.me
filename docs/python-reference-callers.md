# Abgeschlossene Entfernung der Python-Referenzpfade

Es gibt nur noch eine Build-Implementierung: Rust. Die früher hier aufgeführten
Python-/Compare-Aufrufer und die vollständigen Referenzimplementierungen sind
entfernt. Alte Paritätsberichte sind historische Migrationsnachweise.

| Aufgabe | Zuständigkeit |
| --- | --- |
| Regionaler PBF-Build, Graph, Hydrologie und Flächen | Rust |
| SVG einschließlich gespeicherter Modelle und radialer Gewässerdiagramme | Rust |
| GeoJSON, Manifest, Katalog, Kacheln und native Veröffentlichung | Rust |
| Overpass-Erfassung, Wikidata, GKZ und Höhenwerkzeuge | Python-Helfer |
| Lokale Verwaltung, Jobsteuerung, Upload und Benachrichtigungen | Python-/Shell-Helfer |
| Tests | Feste Topologien, fachliche Assertions und native Integrationen |

`--model-backend`, `--regional-backend`, die früheren Fachbackend-Optionen,
`--backend python`, `compare` und `BUILD_ENGINE=python` sind keine verfügbaren
Buildwege mehr. Native Adapter prüfen Datentransport und Artefakte; sie halten
keinen unabhängigen Python-Algorithmus vor.
