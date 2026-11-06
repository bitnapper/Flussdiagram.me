# Verbleibende Python-Referenzpfade

Stand: 6. November 2026, geprüft gegen `7deadd6d7d44c8231e7ab473ffb3d59e5ef3bbd5`.
Dies ist eine Aufruferübersicht der zentralen Einstiege, keine Behauptung,
dass sämtliche transitiven Abhängigkeiten bereits entfernbar sind.

| Einstieg / Aufrufer | Noch benötigte Python-Implementierung | Nächster Schritt |
| --- | --- | --- |
| `cli.main`, Standard `native` | Akquise, neutrale Modelle bei gespeicherten Eingaben, Transport und Validierung; kein Referenzrenderer | Rohdaten-Abnahme ohne Backend-Flag |
| `cli.main`, explizit `python` / `compare` | `pipeline`, Graph/Hydrologie bzw. gespeicherter SVG-Referenzrenderer | Als explizite Referenzfunktion erhalten, bevor Paketgrenzen geändert werden |
| `pipeline.process` (Bibliotheks-API) | Importiert `graph.build_graph`, `hydrology.build_river_model`, `svg_renderer.render_svg`; Default weiterhin Python | Native API und Referenz-API trennen; bestehende Rückgabeverträge nicht still ändern |
| `regional.py`, explizite Python-Build-Engine | `pipeline.process`, Graph-Auswahl und SVG-Ausgabe | Separater Referenzeinstieg; der Rust-Standard von `regional_cli` ist davon getrennt |
| `catalogue.main` / `riverfahrplan-catalogue` | CLI-Default weiterhin Python; `catalogue.py` importiert Graph-Auswahlregeln | PBF-Rust-Einstieg isolieren; JSON-/Mischeingaben und Optionen separat behandeln |
| `river_render_plan_rust.equivalent` und `river_document_rust` bei Compare | Python-Layout und SVG-Fragmente für den unabhängigen Vergleich | Vergleichspfad explizit erhalten; nicht mit neutraler Antwortvalidierung verwechseln |
| `native_model_result` mit vollständigem Graphresultat | `graph_rust._decode` rekonstruiert einen Python-Graphen | Aufrufer der vollständigen API vor einer Entfernung einzeln migrieren |

## Bereits getrennt

- Einzelgewässer-Rohdaten verwenden standardmäßig die gehaltene native Publikation.
- Gespeicherte Modelle verwenden bei Rust/Native einen direkten nativen SVG-Einstieg.
- Gemeinsame SVG-Verträge liegen in `svg_contract`.
- Der ausschließlich von Tests benötigte Vollgraph-Batchleser liegt in
  `tests/native_model_reference.py`.
- Explizite Python- und Compare-Aufrufe sind weiterhin unterstützte Funktionen.

## Reihenfolge der nächsten Bereinigung

1. Rohdaten-End-to-End-Test ohne `--model-backend` ausführen: alle vier
   vorhandenen Layout-/Linkkombinationen, identische JSON-/GeoJSON-/SVG-Dateien
   und gesperrte Referenzimporte.
2. Den produktiven Katalog-PBF-Einstieg isolieren. Der vorhandene Rust-Modus
   akzeptiert nur reine PBF-Eingaben; JSON-/Mischdaten dürfen nicht versehentlich
   ihren unterstützten Pfad verlieren.
3. Bibliotheks-/regionale Referenzpfade ausdrücklich abgrenzen und deren
   Aufrufer migrieren. Erst danach größere Referenzmodule aus dem
   Produktivpaket entfernen.

Overpass, Wikidata, GKZ und Betriebshelfer bleiben Python. Aus einem
referenzfreien nativen CLI-Lauf folgt noch nicht, dass NetworkX oder die
Geometriebibliotheken aus den Paketabhängigkeiten entfernt werden können.

## Abnahme dieses Schritts

Der aus dem oben genannten Quellstand frisch gebaute Debug-Worker besteht
alle vier Rohdaten-CLI-Fälle ohne Backend-Flag. Zusammen mit
`test_single_native_publication_integration.py` bestehen 19 Tests in 4,36 s.
Kein Test wurde übersprungen. Dies ist eine synthetische Funktionsabnahme,
kein DACH-Lasttest oder Performancevergleich. Das Produktionsbinary des
Nutzers muss für die reine Test-/Dokumentationsänderung nicht neu gebaut werden.
