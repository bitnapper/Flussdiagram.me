# Verbleibende Python-Referenzpfade

Stand: 6. November 2026, geprüft gegen `634eb9112e28b43bb8d10a3948c2c4282d5a90ab`.
Dies ist eine Aufruferübersicht der zentralen Einstiege, keine Behauptung,
dass sämtliche transitiven Abhängigkeiten bereits entfernbar sind.

| Einstieg / Aufrufer | Noch benötigte Python-Implementierung | Nächster Schritt |
| --- | --- | --- |
| `cli.main`, Standard `native` | Akquise, neutrale Modelle bei gespeicherten Eingaben, Transport und Validierung; kein Referenzrenderer | Abgenommen: vier Layout-/Linkkombinationen ohne Backend-Flag |
| `cli.main`, explizit `python` / `compare` | `pipeline`, Graph/Hydrologie bzw. gespeicherter SVG-Referenzrenderer | Als explizite Referenzfunktion erhalten, bevor Paketgrenzen geändert werden |
| `pipeline.process` (Bibliotheks-API) | Referenzfunktionen werden erst beim Aufruf geladen; vorbereitete kompakte Native-Publikation bleibt ohne Referenzimporte; Default weiterhin Python | Native API und Referenz-API trennen; bestehende Rückgabeverträge nicht still ändern |
| `regional.py`, explizite Python-Build-Engine | Graph-Auswahl sowie `pipeline.process` und SVG-Renderer für Referenzläufe. Vorbereitete native Batch-Modelle publizieren River-JSON, GeoJSON und SVG direkt über die nativen Adapter. | Separater Referenzeinstieg; der Rust-Standard von `regional_cli` ist davon getrennt |
| `catalogue.main` / `riverfahrplan-catalogue` | `auto` nutzt Rust für PBF, JSON und Mischdaten. Python bereitet JSON- und Mischeingaben auf. Leere Kataloge und JSON-Aufrufe mit `--geometry-backend rust/compare` behalten ihren bisherigen Pfad. | `--backend python` bleibt als Referenz verfügbar. |
| `riverfahrplan-manifest` | Die CLI nutzt standardmäßig Rust. `--backend python` und `--backend compare` verwenden die Referenzimplementierung. | Die Bibliotheksfunktionen behalten ihre bisherige Standardwahl. |
| `river_render_plan_rust.equivalent` und `river_document_rust` bei Compare | Python-Layout und SVG-Fragmente für den unabhängigen Vergleich | Vergleichspfad explizit erhalten; nicht mit neutraler Antwortvalidierung verwechseln |
| `native_model_result` mit vollständigem Graphresultat | `graph_rust._decode` rekonstruiert einen Python-Graphen | Aufrufer der vollständigen API vor einer Entfernung einzeln migrieren |

## Bereits getrennt

- Einzelgewässer-Rohdaten verwenden standardmäßig die gehaltene native Publikation.
  Der native GeoJSON-Dateiexport ruft seinen Adapter direkt auf. Die Python-
  Geometrie wird für Referenz- und Vergleichsaufrufe separat geladen.
- Gespeicherte Modelle verwenden bei Rust/Native einen direkten nativen SVG-Einstieg.
- Gemeinsame SVG-Verträge liegen in `svg_contract`.
- Der ausschließlich von Tests benötigte Vollgraph-Batchleser liegt in
  `tests/native_model_reference.py`.
- Explizite Python- und Compare-Aufrufe sind weiterhin unterstützte Funktionen.

## Nächste Bereinigung

Die verbleibenden Aufrufer der vollständigen Bibliotheks-API und des expliziten
Python-Regionalpfads erfassen und abgrenzen. Insbesondere liefert die nichtkompakte
Native-API weiterhin ein vollständiges Python-Modell zurück; dieser Vertrag darf
nicht durch einen kompakten Publikationsbericht ersetzt werden.

Overpass, Wikidata, GKZ und Betriebshelfer bleiben Python. Aus einem
referenzfreien nativen CLI-Lauf folgt noch nicht, dass NetworkX oder die
Geometriebibliotheken aus den Paketabhängigkeiten entfernt werden können.

## Abnahme der Standardinstallation

Der Wheel-Test installiert das gebaute Paket in einer frischen Umgebung
ohne Extras und prüft, dass NetworkX fehlt. Mit Release-Worker und `osmium`
führt er einen kleinen PBF-Regionalbuild und dessen inkrementelle Wiederholung,
den Einzelgewässerexport, den Manifest-Export, den Katalog-Export für JSON,
PBF und Mischdaten sowie den Website-Refresh aus. Die Testdaten werden
lokal erzeugt.

```bash
RIVERFAHRPLAN_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry" \
  bash scripts/smoke-test-wheel.sh
```

## Abnahme der Pipeline-Importgrenze

Ein frischer Python-Prozess sperrt NetworkX sowie Graph, Hydrologie, QA,
Metadaten und SVG-Referenzrenderer. Der tatsächliche dekorierte
`pipeline.process`-Einstieg reicht vorbereitete native Daten unverändert an
`native_publication.process_prepared` weiter und weist unvollständige
Anfragen zurück. Die Publikationsfunktion ist in diesem Test ersetzt:
Er prüft Importtrennung und Weiterleitung, keine Worker-Ausführung.

Zusammen mit `test_cli_pipeline.py`: 15 Tests bestanden.
35 ausgewählte Rust-/Compare-Vergleichstests wurden in dieser Umgebung wegen
fehlendem ausführbarem Worker übersprungen. Kein DACH-Lasttest.
Für diese reine Python-Importänderung ist kein Rust-Neubau erforderlich.
