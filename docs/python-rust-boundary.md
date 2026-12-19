# Python/Rust entry-point boundary

## Aktueller CLI-Standard

`flussdiagramme` verwendet jetzt standardmäßig `--model-backend native`.
Die nachfolgenden Abschnitte beschreiben die einzelnen historischen
Trennungsschritte; ihre Angaben zum damaligen Python-Standard sind überholt.
Ein expliziter `--rust-command` hat Vorrang vor dem Release-Binary im
Quellcheckout und vor `flussdiagramme-catalogue-geometry` in `PATH`.
Fehlt ein ausführbarer Worker, endet die CLI vor Akquise und Ausgabe mit
Exitstatus 2 und einem Hinweis auf Installation bzw. `--model-backend python`.
Es gibt weder automatisches Kompilieren noch einen stillen Python-Fallback.
`--help` und die explizite Python-Auswahl benötigen keinen Worker.
`rust` und `compare` bleiben explizite Fachadapter-Modi; Bibliotheksdefaults
und regionaler Build ändern sich nicht.


The regional default (`flussdiagramme-regional-build`, Rust engine) imports the
native CLI wrapper without importing the Python regional build, graph,
hydrology or SVG renderer. `--build-engine python` explicitly selects the
reference pipeline.

The single-river CLI (`flussdiagramme`) now loads implementations only after
argument validation:

- Help and argument parsing use shared CLI choices only.
- `--river-json-input` reads the neutral model through `model_io` and renders
  it without importing the OSM pipeline, graph or hydrology. This applies to
  Python SVG output and the `rust`, `native` and `compare` adapter selections.
- Raw OSM input and Overpass use `osm_acquisition` first. Download/cache,
  relation expansion and raw JSON read/write do not import graph, hydrology or
  rendering modules. The processing pipeline is imported only after successful
  acquisition (and optional raw-data output). CLI options and the default
  Python backend are unchanged.
- The generic worker transport no longer imports NetworkX. NetworkX is loaded
  only when decoding an actual graph response.

This does **not** retire the Python implementation. Saved-model Rust rendering
still uses Python model reconstruction and SVG contract validation; compare
also renders the Python reference. Those remaining callers must be separated
before removing the reference implementations or their package dependencies.

No Rust source, embedded profile or build receipt changes are needed for this
step. It does not require a Rust binary rebuild or invalidate native caches.

## Focused validation

`python -m unittest discover -s tests -p test_single_cli_isolation.py -v`

The tests launch isolated interpreters with site-packages disabled and an import
guard for the old pipeline and graph dependencies. They render saved models in
all three layouts, exercise argument errors and generic worker transport, and
check that malformed native SVG responses fail without replacing an existing
output file. The worker in these transport tests is a stub, not the Rust binary.


## Portable profile generation

`scripts/export-native-defaults.py` now composes the profile directly from
shared declarative modules: `feature_specs`, `model_rules`, `pbf_filters`,
`svg_layout`, `native_contracts` and `native_configuration`. The Python reference
imports the same definitions through compatible existing import locations.
The generator no longer constructs a full build plan or imports worker,
graph, hydrology, renderer, NetworkX, Shapely or PyProj modules.

`native_configuration.model_configuration(..., portable=True)` emits the
accepted portable ordering contract, compensated sums and null host-library
bindings. The default executable mode retains the existing host ordering
validation, Python sum-mode detection and GEOS/PROJ runtime discovery. The
preparation helper and persistent worker use this same configuration builder.

Validation includes an isolated interpreter with site-packages disabled and
execution-module imports blocked, an independently composed executable-plan
comparison, and host-binding/validation tests. No generated Rust profile or
Rust source changes are part of this extraction.

At extraction, main already has a stylesheet mismatch: `styles/default.css`
uses continuous transfer lines, while `native-defaults.json` still contains
`.branch-transfer{stroke-dasharray:12 3}`. Both the old and new generators use
the current stylesheet and produce identical output; neither output matches
that older embedded CSS. The existing compiled-profile equality test continues
to expose this mismatch. Regenerating the embedded profile is a separate
behavior change requiring a Rust rebuild and cache-impact assessment.


## OSM acquisition and remaining single-river work

`waterway_selection` owns the shared tag/membership rules used to select main
Ways and request complete side-stream/transfer relations. `graph` re-exports
these definitions; their semantics and ordering are unchanged. `pipeline`
likewise re-exports its former acquisition functions for existing callers.
The new acquisition entry point can use an injected Overpass client without
loading `requests`; the real HTTP client is loaded when needed.

The native single-river pipeline now uses the existing schema-87 publication
response after all model stages. It transfers the neutral model plus main-Way
IDs, main-edge keys and graph counts instead of fetching and decoding the full
NetworkX graph. The retained-batch and freshly computed single-river paths use
the same validated publication response. Model/dataset handle ownership and
cleanup remain unchanged.

The general `native_model_result` API still returns the full graph by default
for reference callers; the pipeline opts into `publication_graph=True`.
Model-only callers retain `include_graph=False`. Conflicting options fail
before work starts. Python/compare graph backends are unchanged.

This removes the full graph round trip, not all Python work: the neutral model
is still reconstructed and publication adapters still run in Python. Python
reference QA may construct a smaller main-edge graph, and package dependencies
remain necessary. Further retirement must preserve those contracts before
removing the reference implementations.

Focused acquisition tests run with graph/hydrology/rendering and third-party
imports blocked. They cover raw-data round trips, expanded Overpass queries,
cache hits, forced refresh, disabled cache, explicit membership roles and a
CLI input failure before processing imports. Existing CLI, feature and reviewed
graph-reference tests additionally check output behavior.


Single-river publication tests cover validated compact facts, forbidden full
graph decoding, caller-owned dataset retention, cleanup on stage/response errors,
model-only/full-graph API compatibility and reference-QA parity. Native integration
tests compare River-JSON, GeoJSON and SVG byte-for-byte against a full-graph
transfer baseline across layouts, scales and link modes; they require the
configured Rust test binary.


## Staged publication compatibility

The schema-87 switch in #570 exposed a worker-side assumption: publication
accepted only a two-field batch envelope, while individual model stages retain
additional working fields. The worker now also accepts completed staged values
with schema version 1, matching `river_id`, and a live `dataset_snapshot` whose
revision still matches the retained source. Graph/model validation is unchanged.
Incomplete, foreign, missing-source and stale-source states are rejected; the
projection does not mutate retained values or accounting. Two-field batch
results remain independent of source lifetime.

This correction changes the Rust binary. Rebuild the worker before testing
native single-river publication. A changed binary hash can invalidate native
build caches, so an incremental DACH run is not guaranteed to remain a cache hit.


Verification of the staged compatibility correction: the old debug worker
reproduced `publication requires graph and model`. After rebuilding, all five
Rust publication tests passed and all 32 selected Python/worker/CLI tests passed,
including the four previously skipped real-worker byte comparisons. This is a
synthetic single-river check, not a full DACH build or performance measurement.

### Einzelgewässer: gehaltenes Modell bis zur Ausgabe

Der Rohdatenpfad der CLI mit `--model-backend native` verwendet
`native_publication.process_single`. Ein gemeinsamer Context Manager hält
Datensatz und fertiges Modell bis nach QA, River-JSON, optionalem GeoJSON und
SVG im Worker. Python liest nur Schema-124-Fakten sowie Modellmetadaten;
`RiverModel.from_dict`, der vollständige Modelltransfer und die Graphdekodierung
entfallen in diesem Pfad. Die vorhandenen Adapter prüfen weiterhin Identität,
Diagnoseherkunft und Ausgabedateien. Auch bei Publikationsfehlern werden die
gehaltenen Handles freigegeben.

CLI-Standard (`python`), `rust`/`compare`, gespeicherte Modelle und die bisherige
`pipeline.process`-API behalten ihre Verträge. Akquise, Adapter und Metadaten
bleiben Python; diese Änderung entfernt keine Python-Referenzalgorithmen.
Der regionale DACH-Build wird dadurch nicht beschleunigt. Es wird kein neues
Rust-Protokoll benötigt, aber der Worker muss die bereits eingeführte
Unterstützung für gestufte Publikationsmodelle aus PR #572 enthalten.

### Importgrenze der nativen Veröffentlichung

`model_diagnostics` enthält die gemeinsamen Status-/Diagnosemeldungen,
`qa_finding` den neutralen QA-Ergebnisdatensatz. Native Publikations- und
QA-Adapter importieren diese Hilfen direkt und laden dafür weder `pipeline`
noch die Python-Graph-/Hydrologieimplementierung oder NetworkX.
`pipeline._report_model_diagnostics` und `qa.QaFinding` bleiben als Aliase
für bisherige Aufrufer erhalten. Die Referenzalgorithmen selbst bleiben für
`python` und `compare` verfügbar.

Ein isolierter Test sperrt die Referenzimporte auch während der nativen
Einzelgewässer-Publikationssteuerung. Dabei werden Worker und Dateischreiber
ersetzt; QA-Dekodierung und Diagnoseausgabe laufen tatsächlich. Dies ist ein
Importgrenzentest, kein zusätzlicher Rust-/DACH-Performance-Nachweis.

### Direkter nativer SVG-Einstieg

`native_svg.render_retained_svg` veröffentlicht gehaltene Modelle direkt über
den bestehenden Schema-125-Adapter. Einzel- und Batch-Publikation laden dafür
nicht mehr `svg_renderer`. Layoutauswahl, Linkmodus und CSS-Konfliktprüfung
liegen gemeinsam in `svg_output`; der bisherige Renderer verwendet dieselben
Prüfungen und delegiert seinen `native_publication=True`-Pfad an den neuen Einstieg.
Die gestufte Dateiausgabe, Hash-/Identitäts-/XML-Prüfung bleiben im bisherigen
Adapter. Fehler ersetzen keine vorhandene Ausgabedatei.

Die Tests sperren den Referenzrenderer während eines echten Adapteraufrufs mit
simulierter Worker-Datei. Sie prüfen Optionsweitergabe, alle Layouts/Linkmodi,
CSS und Ablehnung fehlerhafter Hashes. Diese Tests ersetzen keinen neuen
Rust-Geometrie- oder Performancevergleich. Rust-Code und Cache bleiben unverändert.

### Durchgängige Abnahme mit echtem Worker

`tests/test_native_cli_isolation_integration.py` startet die CLI in einem neuen
Python-Prozess und sperrt dabei NetworkX, Python-Graph/Hydrologie, die
Referenzpipeline, Referenz-QA und den Python-SVG-Renderer. Gleichzeitig sind
vollständiger Modell-/Graphtransfer und `RiverModel.from_dict` verboten.
Die tatsächlichen Rust-Dateien werden für alle drei Layouts und vier Linkmodi
byteweise mit der bisherigen nativen Pipeline verglichen (River-JSON, GeoJSON,
SVG). Damit werden Importgrenzen und Ausgabeparität gemeinsam geprüft.

Der bestehende CI-Job `catalogue-rust` baut den Worker und setzt
`FLUSSDIAGRAMME_TEST_RUST_COMMAND` für die komplette pytest-Suite unter Python
3.10, 3.12 und 3.14. Der Test läuft dort automatisch mit. Ohne diese Variable
wird er wie die übrigen optionalen Worker-Tests übersprungen. Er ersetzt keinen
DACH-Lasttest und misst weder Geschwindigkeit noch Spitzenverbrauch.


### Gespeicherte Modelle: direkter Rust-SVG-Einstieg

Die CLI verwendet für `--river-json-input` mit `--model-backend rust` oder
`native` jetzt `native_svg.render_saved_svg`. `svg_contract` enthält die
unveränderten gemeinsamen Plan-Datentypen, Titel und Identitätsregeln; die
native Planvalidierung importiert dafür nicht mehr den Python-Renderer.
`python` und `compare` behalten ihren bisherigen Einstieg. Modellrekonstruktion
und Protokollvalidierung bleiben Python; dies entfernt noch nicht den gesamten
Referenzrenderer. Altwasserfilter, CSS-Auswahl und gestufte Dateiausgabe bleiben
erhalten. Rust-Code, Schema und Cache werden nicht geändert.

`tests/test_saved_native_svg_isolation.py` vergleicht mit echtem Worker alle
drei Layouts und vier Linkmodi byteweise mit dem bisherigen Rust-Einstieg.
Der CLI-Unterprozess sperrt den Referenzrenderer und die Graph-/Hydrologieimporte.


### Separater Katalog-CLI-Einstieg

`flussdiagramme-catalogue` startet jetzt `catalogue_cli.main`. Parser und
Rust-PBF-Ausgabe laden die Python-Katalogimplementierung nicht. Schema und
Manifestidentitäten liegen in `catalogue_contract`; `catalogue` exportiert die
bisherigen Namen und `main`/`make_parser` weiter. Der Python-Zweig lädt seine
Implementierung erst nach der Backendwahl. CLI-Default bleibt Python;
`--backend rust` bleibt auf reine PBF-Eingaben beschränkt. JSON-/Mischeingaben,
Filter, Manifest-/BBox-Verarbeitung, Ausgabevalidierung und atomare Ersetzung
bleiben erhalten. Kein Rust-/Schema-/Cachewechsel.

Die Prüfung umfasst echte PBFs mit Rust und osmium, isolierte native CLI-Aufrufe
mit gesperrten Referenzimporten, JSON-/Mischdaten sowie Fehlerfälle, die vorhandene
Ausgaben bewahren. 38 Tests bestanden; kein DACH-Lastlauf.


### Automatische Katalog-Backendwahl

Der Katalog-CLI-Standard ist jetzt `auto`: reine PBF-Eingaben verwenden Rust,
JSON-/Mischeingaben Python. `python` und `rust` bleiben explizit wählbar.
Die Worker-Suche verwendet dieselbe Prüfung wie die Einzelgewässer-CLI:
expliziter Pfad, Release-Binary im Checkout, dann PATH. Fehlermeldungen nennen
hier `--backend python`. Der experimentelle Geometrievergleich bei reinen PBFs
benötigt ausdrücklich `--backend python`. Bibliotheksdefaults, Rust-Protokoll
und Cache bleiben unverändert. Frühere Angaben zum Katalog-Python-Standard
in den historischen Abschnitten gelten damit nicht mehr.
