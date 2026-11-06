# Native Modell-API und Referenzgraph

Die Modell-APIs in `native_model.py` haben unterschiedliche Rückgabeverträge:

| API | Ergebnis | Python-Vollgraph |
| --- | --- | --- |
| `build_native_river_model` | neutrales `RiverModel` aus einem Datensatz | nein |
| `read_native_river_model` | neutrales `RiverModel` aus PBF-Eingaben | nein |
| `native_model_result(include_graph=False)` | `(None, RiverModel)` | nein |
| `native_model_result()` | `(GraphResult, RiverModel)` | ja |
| `native_model_result(publication_graph=True)` | Publikationsgraph und Modell | kompakte Graphfakten über `publication_graph` |

Der Vollgraphdecoder wird erst im Zweig mit `include_graph=True` geladen.
Die beiden Modell-APIs fordern ausschließlich `/model` an; sie laden weder
Graphdecoder noch NetworkX. Die neutrale Modellrekonstruktion bleibt Python.

## Verbleibende Aufrufer

- `pipeline.process` benötigt für nichtkompakte native Publikation weiterhin
  Modell und kompakte Graphfakten für die bestehenden Export-/QA-Adapter.
- `regional_model_batch.render_regional_model_batches` übergibt gehaltene
  Modellschlüssel an den vom Aufrufer gelieferten Rendercallback. Vorbereitete
  Metadaten aktivieren optional die kompakte Publikation.
- `regional_cli.main` lädt `regional._run_python` ausschließlich bei
  expliziter Python-Build-Engine. Der Rust-Standard verwendet
  `regional_native_cli.run`.

Diese Verträge erlauben noch keine Entfernung der Graph-/Referenzmodule aus
dem Paket. Als Nächstes ist die Importgrenze des regionalen CLI-Einstiegs
einschließlich der ausdrücklichen Python-Auswahl separat abzusichern.

## Tests

`tests/test_native_model_import_boundary.py` führt jede der vier Varianten
in einem frischen Python-Prozess aus. Modell-only-Fälle sperren
Graphdecoder, Graph, NetworkX, Hydrologie und SVG-Referenzrenderer.
Der Vollgraph-Fall verwendet den echten Python-Decoder.

Die gehaltene Worker-Operation ist ersetzt: Die Tests prüfen Importgrenzen,
angeforderte Resultatteile, Rückgabetypen und das Verlassen des Kontextes,
nicht PBF-Import oder Rust-Berechnungen. Vier Tests bestanden; kein Lasttest.
