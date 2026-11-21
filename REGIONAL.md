# Regional offline build

`riverfahrplan-regional-build` creates a complete static site from one or more
local OSM PBF extracts. It does not contact Overpass and does not require
server-side code after the build.

Rust is the default engine. The command uses the complete Rust pipeline,
including compatible review baselines and automatic model-thread selection.
Provide `--rust-command` and `--runtime-config`; publish only **`OUTPUT/site/`**.
See [native regional CLI](docs/native-regional-cli.md) for installation and options.
There is no automatic fallback when the native runtime is missing.

Use `--build-engine python` explicitly for the Python reference/fallback and its
component-level comparison options. The detailed Python examples below select
that engine deliberately; their output/cache contracts belong to that path.
For Make, set `BUILD_ENGINE=python` to retain a Python installation, or configure
`BUILD_RUST_COMMAND` and `BUILD_RUNTIME_CONFIG` for the default Rust path.

## Build dependency

The build machine needs the `osmium` executable from `osmium-tool`. The Python
package `python-osmium` is a separate API and does not provide this executable.
On Arch-based systems, including CachyOS, `osmium-tool` is available from the
AUR. Verify the installation before starting a large build:

```bash
command -v osmium
osmium --version
```

The browser and the destination web server do not need `osmium-tool`.

## Download, build and publication entry points

The Makefile delegates to the existing scripts. Create the local configuration once:

```sh
cp config/build.conf.example config/build.local.conf
```

The operational entry points live in `scripts/`: `scripts/build.sh`,
`scripts/update-pbf.sh` and `scripts/upload.sh`. Make and the admin console
use these same scripts.

For an existing checkout, move your private configuration without overwriting a
configuration already present at the new location:

```sh
mkdir -p config
mv -n -- build.local.conf config/build.local.conf
```

The default is `config/build.local.conf` relative to the project root. If that
file is absent, an existing root-level `build.local.conf` remains a fallback.
An explicit `RIVERFAHRPLAN_CONFIG`, Make `CONFIG`, or admin `--config` takes
precedence. Other relative paths inside the configuration still refer to the
project root. Pytest stores its cache in `var/cache/pytest/`; existing caches
and private files are not moved automatically.

The example selects **only** `europe/dach` (Germany, Austria and Switzerland), retains `var/pbf/dach-latest.osm.pbf`, uses 14 render jobs and writes `dist-germany`. `config/build.local.conf` is ignored by Git and is trusted POSIX shell configuration. No configuration is generated or overwritten automatically. When no PBF selection is configured, `scripts/update-pbf.sh` defaults to the single DACH extract. An explicitly configured selection or command-line selection overrides this default; an explicitly empty selection remains an error. Build still requires a configured selection. Existing local configuration is not changed.

```sh
make update-pbf
make build
make incremental
make upload ARGS="--dry-run"
make upload
```

Existing PBFs are updated from the matching Geofabrik replication feed when
`pyosmium-up-to-date` and `osmium` are available in PATH. On Arch/CachyOS these
come from `python-osmium` and `osmium-tool`. Missing tools, unusable replication
state or unavailable diffs fall back to the full download. A failed update keeps
the previous PBF until a complete replacement is available. Force a fresh
snapshot with `make update-pbf ARGS="--full"`. See
[update details](docs/notifications.md#pbf-updates-mit-geofabrik-diffs).

These are independent actions: upload does not build, and build does not download or upload. Run them separately in the required order. `make build` retains the existing full-build cleanup; `make incremental` preserves output and detects changes using the existing render cache. Missing configured PBFs are rejected before cleanup. The current catchment, layout and notification options in `scripts/build.sh` remain in place. This change does not solve separate catchment-output caching or make a worldwide build feasible.

Select several countries by editing only the configuration:

```sh
PBF_REGIONS='europe/germany europe/france europe/denmark'
BUILD_OUTPUT='dist-europe'
BUILD_JOBS=14
```

Each region is a Geofabrik path without `-latest.osm.pbf`, for example `europe/germany/hamburg`. Only these exact extracts are downloaded. They are saved as `var/pbf/<last-path-component>-latest.osm.pbf`; duplicate final names are rejected to prevent overwriting another extract. The build uses the same selection in the same order. Existing conditional HTTP validation, atomic replacement and notifications remain active. Identical OSM IDs are merged by the regional loader; extract coverage still determines whether cross-border rivers are complete. A Planet input/download mode is deferred and is not implemented by expanding this list automatically.

Other configurations and one-off overrides are explicit:

```sh
make update-pbf CONFIG=private/europe.conf
make build CONFIG=private/europe.conf ARGS="--jobs 6 --output dist-check"
make upload CONFIG=private/europe.conf ARGS="--source dist-check --dry-run"
scripts/update-pbf.sh europe/france europe/denmark
scripts/build.sh --pbf-input var/pbf/france-latest.osm.pbf --output dist-check
```

Explicit download region arguments replace the configured region list. Explicit build `--pbf-input` arguments replace configured inputs rather than append Germany. Build `--output` and upload `--source` remain explicit overrides; choose matching paths for a one-off build/upload. Direct script calls load `config/build.local.conf` when present; `RIVERFAHRPLAN_CONFIG` selects another file and rejects a missing file. `make help` lists entry points without requiring a configuration. Activate the existing Python virtual environment before build commands as usual.

## Full regional build

Every `--pbf-input` is filtered once and merged by stable OSM object ID. This
allows neighbouring extracts to complete cross-boundary waterways:

```bash
riverfahrplan-regional-build --build-engine python \
  --pbf-input data/niedersachsen-latest.osm.pbf \
  --pbf-input data/sachsen-anhalt-latest.osm.pbf \
  --pbf-input data/thueringen-latest.osm.pbf \
  --output dist
```

The PBF adapter extracts waterway ways and relations, water areas, coastlines,
weirs, dams, and their referenced objects. It builds one regional index and
then creates a small per-river dataset containing the main ways, three
waterway-connection hops, relevant relation bodies, complete side-channel
relations, intersecting water areas, and waterbody boundary structures. The
existing graph, hydrology, QA, GeoJSON, and SVG code then processes that subset.

The connection depth intentionally mirrors the current Overpass acquisition.
It is not a recursive expansion of every tributary system.

## Small validation build

Use repeatable `--wikidata-id` options to validate a few known rivers before a
full regional run:

```bash
riverfahrplan-regional-build --build-engine python \
  --pbf-input data/niedersachsen-latest.osm.pbf \
  --pbf-input data/sachsen-anhalt-latest.osm.pbf \
  --pbf-input data/thueringen-latest.osm.pbf \
  --wikidata-id Q445057 \
  --wikidata-id Q701512 \
  --output dist-check
```

The Catalogue still contains every supported waterway, including OSM-only identities in the supplied PBFs;
`diagram_available` is true only for successfully rendered requested rivers.

## Limit the published region

Several large neighbouring PBF extracts can be used for complete source data
while the published site is limited to a smaller working area:

```bash
riverfahrplan-regional-build --build-engine python \
  --pbf-input data/niedersachsen-latest.osm.pbf \
  --pbf-input data/sachsen-anhalt-latest.osm.pbf \
  --pbf-input data/thueringen-latest.osm.pbf \
  --region-bbox 9.8,51.3,11.7,52.1 \
  --output dist-harz
```

The rectangle is a practical publication extent, not an administrative
boundary. A waterway is selected only when an actual LineString segment
intersects it; a large overall feature bounding box is not sufficient. The
selected feature keeps its complete geometry from the supplied PBFs so a river
is not clipped at the publication boundary. Incomplete entries without usable
geometry cannot be selected spatially.

The bounding box limits the default batch and the Catalogue. Explicit
`--wikidata-id` options remain diagnostic overrides and can request a river
outside it; such an artefact is not advertised by the bounded Catalogue.

## Output

```text
dist/
  index.html
  app.css
  app.js
  config.js
  manifest.json
  catalogue.geojson
  build-report.json
  build-metrics.json
  build-metrics-details.json.gz
  web-index.json
  catalogue-tiles/
  sitemap.xml
  vendor/
  rivers/
    Q445057/
      river.json
      Q445057.geojson
      Q445057.svg
      # optional with --standalone-svg: Q445057-standalone.svg
```

`build-report.json` records source filenames, spatial selection and unfiltered
source count, total Catalogue entries, requested, successful, and failed
renders, incomplete Catalogue geometries, Structural QA, and the exception for
every failed QID. Local source paths are not published. Report schema version 2
adds the `qa.summary` and `qa.findings` members.

Structural QA runs once over the already loaded relation data before rendering.
It does not issue another PBF or Overpass request and remains available for a
river whose graph or diagram later fails. Every finding provides a stable code,
severity, message and, where available, QID, OSM object identity and structured
details. It currently detects Waterway relations without a main stream,
unsupported nested main relations, unknown member roles, duplicate or missing
members, missing main-Way nodes, unsupported main-Way types, and multiple main
relations for one QID. Findings do not change or repair the source data.

```bash
jq '.qa' dist/build-report.json
```

A failed river does not stop later rivers and does not enter `manifest.json`.
The command normally exits successfully once the partial static site and report
have been written. Use `--fail-on-render-error` in strict automation or CI when
any failed diagram should produce a non-zero exit status.

Existing output files are updated in place. The manifest is rebuilt only from
successful rivers in the current run, so stale partial directories are not
advertised to the browser.

## Preview and deployment

Serve the output through HTTP for local testing:

```bash
python -m http.server --directory dist 8000
```

The complete `dist/` directory can then be copied to an ordinary static web
server. See [`WEB.md`](WEB.md) for browser configuration and interaction rules.

## Parallel builds

The command uses `--jobs auto` by default. Automatic mode leaves one CPU core
and 1 GiB of currently available memory unused, budgets 512 MiB for each render
worker, and never starts more than four workers. Linux cgroup v1/v2 limits are
included, so a container cannot accidentally use the host's larger RAM value. It also
cannot start more workers than there are selected rivers. If available memory cannot be detected,
the CPU, river-count, and four-worker limits still apply.

Use an explicit value to override that conservative choice:

```bash
riverfahrplan-regional-build --build-engine python \
  --pbf-input data/region.osm.pbf \
  --jobs 2 \
  --output dist
```

Only compact per-river datasets are submitted, and at most the resolved worker
count is pending at once. The complete regional dataset stays in the parent
process. PBF loading, regional indexing, area enrichment, and finalisation are
still serial because copying their full datasets into workers would increase
peak memory substantially.

`build-metrics.json` records `jobs_requested`, the effective `jobs`, and
`job_limits` with the CPU, task, memory, and hard limits used by automatic
mode. Compare `--jobs 1`, `--jobs 2`, and `--jobs auto` on the target machine;
worker peak RSS is reported per river and is not a simultaneous total. If real
worker peaks are consistently above 512 MiB, use an explicit lower process
count.

## Boundaries and resource use

Merging neighbouring state extracts helps reconstruct waterways crossing those
state boundaries. It cannot restore objects clipped outside every supplied
extract. The Catalogue exposes missing referenced objects through
`geometry_complete: false`; diagram failures remain in `build-report.json`.

The analysis extraction is deliberately broader than the Catalogue-only
extraction because diagrams need nearby waterways and water structures. Large
state files therefore require more build memory and temporary XML I/O than
`riverfahrplan-catalogue` alone. The browser still receives only the compact
generated artefacts.

## Reusing output

Use `--incremental` for content-checked reuse after PBF updates:

```sh
scripts/build.sh --incremental
```

The direct `riverfahrplan-regional-build` command accepts the same flag alongside the usual PBF, output and jobs options. This mode compares the actual per-river analysis subset: node coordinates and tags, ordered way nodes, relation members and tags, nearby waterways and structures, and the link identities selected for this build. Adding or removing a dependency changes the subset fingerprint. A changed connected waterway invalidates every diagram whose analysis subset uses it. PBF file names, timestamps and OSM version numbers are not the criterion; unchanged contents can be reused after downloading a new extract.

The cache also checks package Python source contents, bundled render styles, a custom stylesheet's contents, layout, vertical scale and standalone SVG mode. Code changes conservatively invalidate all diagram caches, even when a change only affects another package feature. Missing, changed or damaged output files and missing/invalid cache records cause a rebuild. Legacy output without a content record is rebuilt once. Normal successful builds also write content records, so their output can be reused by a later incremental run.

Records are written atomically after successful artifact generation and optional area metadata enrichment. Before a rebuild the old success record is removed; failed jobs remain eligible for retry. `--resume` and `--incremental` cannot be combined. Unsafe legacy resume does not create trusted content records.

PBF loading, Catalogue discovery, structural QA and subset/index construction still run. Object contents are hashed once per build and shared between subset fingerprints; complete artifact contents are checked before reuse. Administrative and protected-area metadata are refreshed from the supplied boundary dataset even for reused diagrams. Removing boundary enrichment invalidates the old diagram cache. Manifest, Catalogue, web tiles, SEO pages and build reports are regenerated for the current selection; previously removed waterways are no longer published in those indexes, though old per-river directories are not deleted automatically. Optional catchment processing retains its existing separate behavior.

`reused_rivers` and per-river `reused` entries in `build-report.json` and `build-metrics-details.json.gz` show which work was skipped. The first run against old output performs the normal rendering and establishes the records; the next unchanged run should reuse successful diagrams. A Germany-wide performance estimate still requires measurement on the actual PBFs and machine.

`--resume` reuses complete existing artefact sets. It does **not** compare PBF object changes, source-file hashes, generator versions, stylesheets or render options. Use it only with unchanged inputs and configuration. After a data or renderer update, use `--incremental` or run without reuse; for display-only changes, re-render existing `river.json` models. The root `scripts/build.sh` now makes resume opt-in (`scripts/build.sh --resume`).

The browser starts with `web-index.json` and loads visible Catalogue tiles and selected river files on demand. Full `manifest.json` and `catalogue.geojson` remain build/tool artefacts. Each river has one web SVG by default; `--standalone-svg` additionally creates `<ID>-standalone.svg`. SEO pages and bounded Sitemaps are regenerated during site preparation.

## Optionaler Einzugsgebietsimport

Mit `--catchments nlwkn` kann der Build nach dem Rendering automatisch alle eindeutig zugeordneten Einzugsgebiete aus dem gemeinsamen amtlichen Cache importieren. `--catchment-cache` setzt dessen Pfad, `--catchment-jobs` die Parallelität und `--refresh-catchments` fordert neue Quelldaten an. Ergebnis und zusätzliche Laufzeit stehen in den Build-Berichten. Ein separater GKZ-Gesamtlauf ist auch ohne PBF-Neubuild möglich; die vollständigen Befehle und Grenzen der Zuordnung stehen in [docs/catchment-batch.md](docs/catchment-batch.md).

## Build-Zusammenfassung

Terminal und Apprise unterscheiden `newly_rendered_rivers` (erfolgreich neu gebaut), `reused_rivers` und `failed_rivers`. Die bisherigen `rendered_rivers` bleiben aus Kompatibilitätsgründen die Summe erfolgreicher neuer und wiederverwendeter Diagramme. Diese Zähler stehen im Bericht; neue und wiederverwendete Diagramme auch in den Metriken. `slowest_phase` enthält Schlüssel, Anzeigename und Sekunden der langsamsten gemessenen Phase. Gesamtzeiten werden dabei nicht als einzelne Phase gewertet. Die Gewässerphase umfasst Prüfung, Vorbereitung und Rendering aller Gewässer, nicht nur die reine SVG-Zeit; Website-Ausgabe umfasst Manifest, Katalog, Tiles und SEO. Bereichsanreicherung und optionale Einzugsgebiete werden getrennt gewertet, falls ausgeführt. PBF-Laden ist berücksichtigt, wenn dessen Dauer übergeben wurde.

## Alte Gewässerverzeichnisse manuell aufräumen

Der Build lässt frühere Gewässerverzeichnisse liegen. Das unabhängige Skript vergleicht die direkten Unterordner von `rivers/` mit dem aktuellen `manifest.json`:

```sh
python3 scripts/cleanup-river-output.py dist-germany
# Erst nach Kontrolle der Vorschau:
python3 scripts/cleanup-river-output.py dist-germany --delete
```

Ohne `--delete` werden nur überzählige Verzeichnisse und deren summierte Dateigröße angezeigt; diese ist kein exaktes Maß des belegten Plattenplatzes bei Hardlinks oder komprimierten Dateisystemen. Mit `--delete` werden ausschließlich die zuvor geprüften Verzeichnisse entfernt. Aktuelle Q-/R-/W-IDs bleiben erhalten. Unbekannte Ordnernamen und Verzeichnisse mit Symlinks werden übersprungen. Fehlende/ungültige Manifeste blockieren die Aktion; ein leeres Manifest erlaubt eine Vorschau, aber keine Löschung.

Nur mit dem Manifest der gewünschten vollständigen Veröffentlichung aufräumen: Ein Manifest eines Builds mit eingeschränkter Gewässerauswahl würde andere Gewässer als überzählig ansehen. Während der Prüfung/Löschung keinen Build auf demselben Ordner ausführen. Andere Dateien, Katalogkacheln und Einzugsgebiete werden nicht bereinigt. Build und Upload rufen das Skript nicht automatisch auf. Beim nächsten normalen rsync-Upload können die lokal entfernten Verzeichnisse auch im bisherigen Serverziel gelöscht werden; dessen `--dry-run` zeigt das vorher an.

## Compact build metrics

`build-metrics.json` uses schema version 2. It retains build phase times, memory and job settings, the short `slowest_rivers` list, and at most 100 complete river records in `rivers` (the slowest, retained in catalogue order). `river_count` counts all records, `river_limit` gives the bound, and `details_file` names the compressed detail file. Do not interpret `len(rivers)` as the processed river count.

`river_time_totals` contains summed preparation/render times and nested preparation/model phase times across **all** rivers, including those omitted from the summary. These sums include concurrent worker durations; they are not elapsed wall time. Nested enclosing and contained phase times overlap and must not be added together.

`build-metrics-details.json.gz` preserves every river record and the previous full schema version 1 structure. For routine comparisons upload only the summary; for analysis of a river outside the slowest 100, include the gzip file. Read it with Python's `gzip.open(path, 'rt', encoding='utf-8')` and `json.load`, or `gzip -dc dist-germany/build-metrics-details.json.gz`. No additional build step or option is required. Both files are written through temporary files. Existing status notifications continue to read the small summary. Optional catchment batch timing is appended to the summary after river metrics are written.

## Bewusst zurückgestellte Gewässer

Baggerelbe Derben (`Q91891598`) und Kleine Schweimke (`Q258109`) werden mit Begründung zurückgestellt und getrennt von Renderfehlern gezählt. Änderungen am Inhaltsfingerprint verlangen eine erneute Prüfung. Der lokale Prüfstand liegt neben dem Ausgabeverzeichnis und überlebt dessen Cleanup. Details und Bestätigung eines neuen Prüfstands: [Zurückstellungen](docs/build-deferrals.md).

## Connected standing waters

The build also publishes connected lakes, ponds, reservoirs and basins as selectable map/detail views, with OSM surface area and available Wikidata measurements. No river SVG is generated for these surfaces. See [connected waterbodies and seasonal images](docs/connected-waterbodies.md) for connection rules, output paths and winter-image selection.

## Rust-Komponenten der Python-Referenz-Engine

Die folgenden Optionen gelten bei ausdrücklicher Auswahl von
`--build-engine python`.

Der optionale Modus `--model-backend native --rust-command /pfad/zum/worker`
verwendet die vollständige gehaltene Rust-Modellkomposition. Er unterstützt
serielle und parallele Läufe sowie `--incremental` mit eigenem Backend-
Fingerabdruck. `--resume` ist dabei wie bei den bisherigen Rust-Backends
gesperrt. Ohne diese Option verwendet die Python-Engine `--model-backend python`.
Details und verbleibende Python-Anteile:
[nativer Modelleinstieg](docs/native-model-entry-migration.md).

Für PBF-Builds kann zusätzlich `--regional-backend native --jobs 2
--structural-qa-backend rust` gewählt werden. Dieser Einstieg bereitet Katalog
und QA ohne vollständige Python-OSM-Region vor. Die ursprüngliche
Tag-Schlüsselreihenfolge wird direkt beim nativen Import erhalten; ein
zusätzlicher XML-Schlüsselstrom ist nicht mehr nötig. In der Python-Engine
gilt standardmäßig `--regional-backend python`.
Details und Messgrenzen:
[native Regionalvorbereitung](docs/native-regional-preparation.md) und
[PBF-Tag-Reihenfolge](docs/native-pbf-tag-order.md).

Der native Regionalmodus unterstützt auch `--jobs N` und `--jobs auto`.
Die Region bleibt einmal im Koordinator; parallele Prozesse erhalten nur
Flussausschnitte und starten dafür eigene Rust-Worker. Die Zahl wartender
Flussjobs ist auf die effektive Prozesszahl begrenzt. `--native-cache-mib`
gilt als geschätztes Budget je Rust-Worker, nicht als gemeinsames RAM-Limit.
Der serielle Modus mit `--jobs 1` nutzt weiterhin direkt gehaltene Teilmengen.
Details: [native Parallelisierung](docs/native-regional-parallel.md).
Die parallelen Flussworker erhalten ihre nativen Daten inzwischen direkt
über temporäre, von Rust geschriebene Teilmengen. Dafür den Rust-Worker neu
kompilieren; die CLI-Optionen bleiben gleich. Ablauf, Grenzen und Messwerte:
[direkte Flussdatenübergabe](docs/native-subset-transfer.md).
Die native JSON-Publikation nutzt außerdem einen kompakteren geordneten
Transport und begrenzt Wasserflächen-Anfragen auf die veröffentlichten
Flüsse: [Publikations-JSON](docs/native-publication-json.md) und
[JSON-Text ohne Typbaum](docs/native-json-text.md).
Bei temporären Kachelresten: [Diagnose und Fehlerbericht](docs/native-tile-cleanup.md).

Ein separater serieller Modell-Batch ist mit `python -m riverfahrplan.native_batch`
verfügbar. Er verarbeitet eine Flussliste in Rust und exportiert neutrale Modelle
mit `batch-report.json`. Im Website-Build ist die Integration experimentell
mit `--native-model-batch-size N --jobs 1` zuschaltbar; siehe
[Website-Integration](docs/native-regional-model-batch-site.md). Der neue Worker muss gebaut werden. Aufruf, Fehlerbericht,
Budgets und API: [Nativer Modell-Batch](docs/native-regional-model-batch.md).


Mit aktivierter Modell-Batch-Integration können `--native-model-workers 2`
zusätzlich zwei Rust-Modellthreads verwenden, während `--jobs 1` bleibt.
Standard ist ein Modellthread. Die neue parallele Operation erfordert einen
aktuellen Rust-Build. Besitz, feste Budgetanteile, Fehlergrenzen und Messung:
[Native Modellparallelität](docs/native-model-parallel.md).
