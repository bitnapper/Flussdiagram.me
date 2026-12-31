# Static web application

The `src/flussdiagramme/resources/web/` directory contains the dependency-light
browser application for the generated river artefacts. It is shipped in the
Python wheel and uses plain HTML, CSS, and JavaScript with a local copy of
Leaflet 1.9.4. It has no server-side component, package manager, framework, or
CDN dependency. A small Python staging step adds content-derived versions to
the local asset URLs before deployment.

The public application is branded **Flussdiagram.me – World Wide Waterways**. Its canonical production URL is `https://flussdiagram.me/`; `https://www.flussdiagram.me/` is an equivalent hostname provided by the hosting configuration. The HTML canonical link always points to the non-`www` origin.

## Browser-rendered diagrams

The native regional build supports an optional WebAssembly renderer. Install
the Rust target once on the build host and use a separate output directory
for the first trial.

```sh
rustup target add wasm32-unknown-unknown
make incremental BUILD_BROWSER_DIAGRAMS=1 ARGS="--output dist-browser"
```

The example uses the configured PBF inputs. To keep this format on subsequent
builds, set `BUILD_BROWSER_DIAGRAMS=1` in `config/build.local.conf` and select
the desired output there. The admin build settings expose the same option.
Use the local worker built from this checkout. Switching formats invalidates
the river checkpoints. A website-only refresh retains the installed renderer
and cannot convert older data. The default value `0` keeps static SVGs.

In browser mode each published river or standing water has one detail file,
`rivers/<id>/river.json.gz` or `waterbodies/<id>/waterbody.json.gz`. The top-level
model includes a `geojson` FeatureCollection. The manifest identifies this
layout with `artifacts.browser_diagram: true` and `artifacts.river_json`.
The regular build links its working copy into the site when possible. Map
tiles, catchment downloads, overview indices and HTML pages remain separate.

Browser builds also store map tiles as `.geojson.gz`. Serve these files directly
at their published URLs. No server-side decompression or second copy is needed.
The viewer uses `DecompressionStream("gzip")` when the response still has a gzip
header. It also accepts responses already decoded by HTTP and older sites
with uncompressed detail files. Deploy the updated viewer and indexes together
with the data. The classic SVG build keeps its original filenames.

The first diagram loads a same-origin Web Worker and a shared, content-versioned
WASM module. The worker runs the Rust layout and SVG code on the selected model
without the map geometry. It reuses the compiled module and creates a fresh
instance per selection. The viewer sanitises the SVG before inserting it into
the page. The legend controls hide diagram layers without moving the remaining
elements. Preferences last until the page is reloaded.

Serve the entire site over HTTP(S), including `diagram-worker.js` and
`diagram-*.wasm`. The worker loads the binary as an ArrayBuffer. If a content
security policy is configured, it must permit same-origin workers and
WebAssembly compilation. Direct links to individual SVG and GeoJSON files
are unavailable in this mode. Keep the static format for consumers requiring
those URLs. The WASM renderer needs a current browser with JavaScript enabled.

For the native comparison test, set `FLUSSDIAGRAMME_TEST_RUST_COMMAND` to the
built native worker and `FLUSSDIAGRAMME_TEST_WASM` to
`rust/browser-diagrams/target/wasm32-unknown-unknown/release/browser_diagrams.wasm`.
Run `python -m pytest tests/test_browser_diagrams.py` with Node.js and osmium
available.

## Deployable output

`scripts/render-test-series.sh` prepares the complete web application in its
output directory after generating `manifest.json` and `catalogue.geojson`. The
resulting directory can be copied unchanged to any ordinary static web server:

```text
test-output/
  index.html
  app.js
  app.css
  config.js
  vendor/
  manifest.json
  catalogue.geojson
  web-index.json
  catalogue-tiles/
  oder/
  oker/
  ...
```

A web server is required because browsers normally do not allow `fetch()` to
read sibling JSON and SVG files from a `file://` URL. No special routing,
rewrites, executable code, or application server is required.

For a local check with Python installed:

```bash
python3 -m http.server --directory test-output 8000
```

Then open `http://localhost:8000/`.

To update only the web client in an existing output directory without rendering
the rivers again, run:

```bash
uv run flussdiagramme-web-assets dist-harz
```

Without `uv`, use the command from the project's virtual environment:

```bash
.venv/bin/flussdiagramme-web-assets dist-harz
```

The command derives twelve-character SHA-256 versions from the exact asset
bytes. It updates the references in `index.html` and the font references in
`app.css`; deployment-specific `config.js` and generated river artefacts keep
their stable URLs. Manual `?v=...` increments are therefore unnecessary.

On nginx, serve the directory with `index index.html;` so the public start URL
is `/`. To redirect existing external `/index.html` links without catching
nginx's internal `index` redirect, place this rule in the site's `server` block:

```nginx
index index.html;
if ($request_uri ~ "^/index\.html(?:\?|$)") {
    return 301 /$is_args$args;
}
```

Keep the site's existing `root` and `location` configuration. Test and reload
nginx after changing its configuration (`nginx -t` and `nginx -s reload`). The
browser retains a river fragment in links such as `/index.html#wikidata=Q884175`;
the web application also normalizes already loaded links to `/#wikidata=Q884175`
without adding an extra history entry. The legal-page home links use `./`.

### HTTP caching with nginx

nginx does not read per-directory configuration such as Apache `.htaccess`
files. Cache headers must be configured in nginx itself. The repository contains
the ready-to-include `deploy/nginx-cache.conf` snippet. Install it outside the
document root, for example as
`/usr/local/etc/nginx/snippets/flussdiagramme-cache.conf` on FreeBSD:

```bash
doas install -d -m 0755 /usr/local/etc/nginx/snippets
doas install -m 0644 deploy/nginx-cache.conf \
  /usr/local/etc/nginx/snippets/flussdiagramme-cache.conf
```

Then include it inside the site's `server` block:

```nginx
include /usr/local/etc/nginx/snippets/flussdiagramme-cache.conf;
```

The snippet caches automatically versioned CSS, JavaScript, fonts, and vendored
assets for one year with `immutable`. HTML, JSON, GeoJSON, SVG, XML, and `config.js`
are stored but revalidated before reuse; unchanged files can therefore use an
ETag-backed `304 Not Modified` response. After installing or changing it, run:

```bash
doas nginx -t
doas service nginx reload
```

Do not copy the snippet into the public web
directory: nginx would serve it as a file rather than apply it as configuration.

## Runtime data flow

The application loads `web-index.json` at startup. Search results show the
catalogue name and, in parentheses, the modelled receiving water or the proven
primary outflow of a standing waterbody when available. The receiving water
can be used to narrow the search. For waterways without Wikidata or
an OSM relation, the result shows the Way on the last modelled main-stem
segment when that Way is unique. The stable diagram identifier and OSM
aliases continue to resolve as before. From the configured
minimum zoom (13 by default), it loads clipped catalogue tiles for the
viewport and lists each waterway once. A feature without a diagram remains
visible but is marked as unavailable. Detailed
Detailed River GeoJSON is fetched only after selecting a waterway. Resolved and
in-flight requests remain in a session-wide cache; failed requests are removed
so later navigation can retry them.

Selecting an available waterway reuses its cached detailed GeoJSON when
available and loads its River JSON and web SVG (`<ID>.svg`) through the relative paths
in the manifest. Leaflet highlights and
fits the detailed geometry. The SVG is parsed and inserted inline so host-mode
elements can delegate QID navigation back to the application. Selecting a
non-navigation diagram object shows the corresponding River JSON record when a
matching OSM identifier is available. Hovering or keyboard-focusing an
identified diagram object temporarily highlights its exported geometry on the
map. Point events use a circle marker; lines and water-area boundaries use a
contrasting non-interactive overlay.

The current watercourse is linked with `#wikidata=<QID>`. Existing `#river=<QID>` links still resolve. Links can also use `#osm=relation/<ID>`, `#osm=way/<ID>`, or `#lawa=<Kennzahl>`. OSM aliases come from the main-stem identities in `web-index.json`; LAWA aliases come from `ref:fgkz` on main-course OSM Ways and relations. LAWA values known only through Wikidata P3866 are displayed in metadata but do not have a build-time alias. A shared OSM or LAWA identifier is not assigned to an arbitrary river: the overview reports the matching QIDs. These aliases require a regenerated Web index; site-only updates rebuild it from the existing manifest when necessary.

Add `expert=true` or `expert=yes` to the query string or fragment to show edit
controls next to differing OSM names, for example
`/#wikidata=Q884175&expert=true`. The OpenStreetMap control opens
`openstreetmap.org/edit` and therefore respects the editor selected in the
user's OSM account. The optional JOSM control points to the local Remote
Control endpoint at `127.0.0.1:8111`; it is a normal link and no request to
JOSM is made until the user activates it. JOSM Remote Control must be enabled
locally. For `incomplete_waterway_relation`, the QA panel groups missing ways
by relation. One JOSM request loads that relation, its members and all missing
ways. Missing mouth and spring roles load the relation, the affected nodes and
only the main-course ways sharing a path segment at those nodes. Older exports
without way IDs need a river rebuild to include those segments.
The expert flag is preserved when selecting another river or returning
to the overview.

When an OSM object is opened, Wikimedia Commons file references in its
`image` and `wikimedia_commons` tags are loaded through the Commons client.
The object photo uses the same preview area as the waterway photo, below the
diagram and above the waterway metadata. The waterway photo is used when the
selected object has no available photo.

The shared preview is a manually controlled carousel with arrows, selectable
dots, keyboard navigation and horizontal touch gestures. With more than nine
images it shows seven nearby dots and a numeric position. A single image has
no navigation controls. Images retain their aspect ratio in a fixed-height area.
Wikidata image files from Commons-media properties include ordinary, winter,
aerial and other views. Deprecated statements and panoramic or spherical
panoramas (`P4291`, `P4640`) are excluded. Preferred statements precede normal
statements within each image type, and winter images come first during the
local winter. OSM image references on the selected waterway are included even
without a Wikidata ID. Duplicate files appear once.

The browser asks the configured Commons API for dimensions, thumbnail, creator,
licence and file-description URLs in batches of at most 50 files. Image files
are fetched when their slide is shown. A language-matched `P2096` media legend
is used as the visible image description and alternative text. The preview
appears directly below the diagram with linked creator, licence, and Commons
source in the caption. Commons HTML metadata is reduced to text and HTTPS links
before it enters the document; a preview is omitted if its attribution metadata
cannot be loaded. The knowledge links use locally constructed inline SVG
symbols, so no icon host is contacted; available Wikipedia sitelinks carry
visible language badges in browser-language order, followed by German and
English where available. Wikidata ID, OSM relation ID, and an optional LAWA
waterbody identifier share one visually grouped identity block above the
remaining river metadata. The identifier is read from `ref:fgkz` on main-course
OSM relations and Ways. Only when OSM has no such value does the identity block
fall back to Wikidata `P3866`; the label always names the source. The facts
table lists both sources separately and compares their values, so the fallback
never hides a mismatch. The compact
river-data block lists only names that differ between OSM and Wikidata, grouped
as plain summaries by source; the detailed evidence remains in the name
comparison table. Names attached to source or mouth nodes are excluded from the
river-name comparison. The source row instead describes a named spring,
waterbody or wetland, or lists the headwaters forming the river at a confluence.
The facts table also counts rendered direct tributaries and traversed water
areas and compares them with direct Wikidata `P974` and `P469` statements.
Rapids and side/distributary branches are excluded because those properties do
not describe them.
Administrative boundaries are not compared as complete lists. OSM records all
administrative areas traversed by the rendered course, whereas Wikidata `P131`
expresses an administrative assignment and need not enumerate every crossed
boundary. The facts table therefore checks only whether each `P131` item has
the same Wikidata ID on a traversed OSM area. The full OSM list remains in the
river-data block; resolved labels and links replace an opaque `P131` marker in
the comparison.
The tributary-orientation row compares the model's `mouth_receiver.bank` with
the selected watercourse's Wikidata `P3871` value. It maps left bank
(`Q27834806`) and right bank (`Q25303601`) explicitly and always describes
the side relative to the receiving watercourse's downstream direction. Missing,
unsupported, ambiguous, and conflicting values remain distinct non-fatal
comparison states.
Area (`P2046`) and volume (`P2234`) claims are shown in a separate
Wikidata-only block because the River JSON model has no equivalent measurement.
Known area units are normalised to square metres and displayed as square
kilometres, hectares, or square metres; known volume units are normalised to
cubic metres and displayed as cubic kilometres or cubic metres. Unsupported
units remain visible with their Wikidata unit ID instead of being converted
incorrectly.

## Configuration

All deployment-specific values live in `config.js`:

- Web-index and manifest base URLs;
- initial map centre and zoom;
- Leaflet zoom snapping (0.25 by default for tighter `fitBounds()` results);
- minimum zoom for spatial catalogue tiles (13 by default);
- Wikidata and Wikimedia Commons API URLs;
- tile URL and Leaflet tile options.

Visual styling lives in `app.css`. In particular, `.metadata-section`,
`.metadata-list`, and `.raw-data` control the metadata block. The
`--side-panel-min-width` and `--side-panel-max-width` custom properties control
the stable map/panel split. The side panel uses at most half of the workspace
and stops growing at its configured maximum, so list and river views do not
move the divider. The workspace has no outer gutter; `--workspace-gap` keeps a
small separation with rounded inner panel edges.

Embedded diagrams use their native SVG `viewBox` width as a maximum rather than
being stretched beyond it. `app.js` exposes that width through the
`--diagram-native-width` custom property; `--diagram-fallback-width` is used
only for SVGs without a valid `viewBox`. Within a narrower panel the SVG shrinks
to the available width and keeps its aspect ratio, so the page does not gain a
horizontal scrollbar. Spare panel width is placed equally on both sides.

The application follows the operating system's preferred colour scheme.
Embedded SVG diagrams inherit the application palette for their background,
labels, guide lines, water features, event symbols, and debug cards, keeping
their text and controls legible in dark mode. Standalone SVG files retain their
self-contained light presentation because no host page stylesheet is present.

The default raster tiles use the OpenStreetMap standard tile service and retain
the required attribution. This is suitable only where the deployment follows
the service's usage policy. A different provider or self-hosted tile URL can be
configured without changing `app.js`.

## Dependency policy

Leaflet is vendored under `src/flussdiagramme/resources/web/vendor/` so deploying
the application does not depend on a JavaScript CDN. Its BSD 2-Clause licence
is included alongside the files. The application does not use Leaflet's marker
or layer-control images; their dormant URL declarations are removed from the
vendored CSS so the static directory contains no unresolved asset references.
Only tile and GeoJSON layers are required.

## Diagram-to-map interaction

River GeoJSON schema 2 keeps the main stem as its first feature and adds
`feature_type=diagram_object` features for events, branches, passages, source
branches, the source waterbody, and the mouth receiver when their loaded OSM
objects have usable coordinates. Each feature carries explicit arrays of OSM
Node, Way, and Relation IDs. The browser indexes those IDs and matches them to
the SVG's `data-osm-*-id` attributes; labels and spatial proximity are never
used as fallback keys. The normal selected-river layer filters for
`feature_type=main_stem`, so interaction features are drawn only while their
diagram object is hovered or focused. Leaving the object, changing view, or
loading another river removes the overlay.

When an embedded SVG object has no existing keyboard target, the browser makes
its identified group focusable and uses its visible label as the accessible
name where available. Existing QID navigation targets remain the keyboard
target for linked waterways rather than creating a duplicate tab stop.

After any view switch the application invalidates Leaflet's cached container
size on the next animation frame. Selected-river `fitBounds()` runs only after
that refresh, preventing the geometry from extending beyond the visible right
edge due to stale map dimensions. Leaflet otherwise rounds a fitted view down
to its default whole zoom levels, which can show nearly twice the necessary
extent. The configurable `zoomSnap: 0.25` keeps the complete river and padding
visible while allowing `fitBounds()` to choose a substantially tighter
fractional zoom level.

## Debug and QA view

The river header exposes an optional Debug control. It displays the selected
river's high-confidence generator findings from
`metadata.qa_findings`, supplements them with branch-local `qa_flags`, and
draws every finding with a matching stable OSM identity as a red or orange map
overlay. The view is diagnostic only: it neither corrects source data nor
changes classification or geometry.

OSM objects listed in the selected-object metadata and QA cards gain a
`/edit?node=…`, `/edit?way=…`, or `/edit?relation=…` link only while Debug
mode is active. No `editor` query parameter is supplied, so OpenStreetMap can
use the logged-in user's preferred editor. Normal diagram labels, names, and
kilometre values remain plain navigation and display content.

The included findings are already part of the public River JSON and must not
contain private curation data. A future optional curation export may additionally
expose named waterways without a linked QID and graph-derived Wikidata
tributary candidates. Such data must remain outside public `dist/` and be
protected by the web server; hiding a control in JavaScript is not access
control. Wikidata comparison and writes remain a separate, explicit workflow.
Missing `wikidata=*` in OSM means “unlinked candidate”, not proof that a
Wikidata item does not exist.

## SEO output at regional scale

When publishing `rivers/<id>.html`, the worker compares the final HTML bytes
with the previous page. Identical pages retain their inode and modification
time through hard links. This also covers standing waters. Changes to the
template, canonical URL or asset versions can affect every page. On filesystems
without hard links the worker writes fresh files.

`make incremental` can reuse pages directly from the installed site.
`make build` temporarily links existing detail pages outside the cleaned
output directory and removes those links on exit. `make website` uses the
same comparison in its staging directory. With `make upload ARGS="--quick"`,
rsync can skip files whose size and modification time match the destination.
The default upload still compares checksums.

Site preparation writes a river page for every manifest entry, `rivers.html`, `robots.txt` and `sitemap.xml`. A Sitemap is capped at 50,000 URLs and 50 MiB of uncompressed UTF-8 XML, following the [Sitemap protocol](https://www.sitemaps.org/protocol.html). Larger builds use `sitemap.xml` as an index pointing to `sitemap-0001.xml`, `sitemap-0002.xml`, and so on, all at the site root. Obsolete generated parts are removed on rebuild; custom Sitemap names are preserved. Publish these parts together with the index.

Headings use locally bundled Libertinus Serif OTF fonts by default; the former TTF preview and `?heading-font=libertinus` switch have been removed. The nginx cache snippet includes both `.otf` and `.ttf`.

## Kartenwerkzeuge und geteilte Ansichten

Die Symbolleiste bietet OSM, Standort, Bearbeiten und Teilen. Bearbeiten erscheint bei ausgewähltem OSM-Objekt auch ohne Expertenmodus. Die Standortermittlung startet erst beim Klick, benötigt HTTPS und eine Freigabe im Browser und verfolgt den Standort nicht dauerhaft. Außerhalb des Buildgebiets bleibt die Karte nutzbar, dort fehlen jedoch die Gewässerdaten.

Teilen verwendet für Gewässer die vorhandenen Wikidata-/OSM-Kennungen, für ausgewählte Einzelobjekte `#osm=node/123` (entsprechend way/relation), ansonsten `#map=18/50.852030/13.513380`. Kartenlinks erhalten auch gebrochene Zoomstufen. Bei fehlender Systemfreigabe wird der Link kopiert oder als auswählbares Textfeld angeboten.

`flussdiagramme-web-assets dist-harz` aktualisiert diese Funktionen ohne PBF-Neubuild. Dabei entsteht `object-index/` aus vorhandenen `river.json`-Dateien. Die erste Erstellung liest diese Dateien; weitere Läufe verwenden anhand von Pfad, Änderungszeit und Größe einen Cache neben dem Ausgabeverzeichnis (`.<Ausgabename>-object-index-cache.json`, nicht veröffentlichen). Nur der benötigte der 256 Indexteile wird beim Öffnen eines Einzelobjektlinks geladen. Mehrfach verwendete Objekte öffnen einen verfügbaren Gewässerkontext in stabiler Reihenfolge. Den gesamten Ordner mit veröffentlichen.

### Mastodon teilen und Kontaktlogos

Bei ausgewähltem Gewässer oder Einzelobjekt erscheint „Auf Mastodon teilen“ in der Kartenleiste. Der Link öffnet die offizielle Seite `https://share.joinmastodon.org/#text=…` mit dem Namen und demselben Link wie die allgemeine Teilen-Funktion. Dort wählt man den eigenen Mastodon-Server und bearbeitet bzw. veröffentlicht den Beitragsentwurf. Es erfolgt kein automatisches Posting und die Teilen-Seite wird erst beim Klick geöffnet.

Die Matrix- und Mastodon-Logos im Impressum und das Mastodon-Symbol sind lokale Inline-SVGs aus Simple Icons; Herkunft und CC0-Verweis stehen in `icons/README.md`. Kontaktadressen und Linkziele werden durch die Logos nicht verändert. Aktualisierung mit `flussdiagramme-web-assets dist-harz`, ohne Neuberechnung der Gewässer.

### OSM-Editorposition

Bearbeitungslinks übergeben neben der OSM-Kennung auch die Position und Zoomstufe der verfügbaren Objektgeometrie als Query und `#map=…`. Dadurch kann eine zuvor im OSM-Editor gespeicherte Kartenposition die gewünschte Ansicht nicht ersetzen. Die Kartenposition stammt aus der Objektgeometrie, nicht aus dem gerade verschobenen Kartenausschnitt. Bei Hauptlauf-Kennungen dient die Hauptlaufgeometrie als Rückfall. Ohne verfügbare Geometrie bleibt der reine Objektlink erhalten. Der im OSM-Konto gewählte Editor wird weiterhin nicht überschrieben.

Die Übersicht bietet eine lokale Suche über die Fließgewässer und stehenden
Gewässer im Buildgebiet. Zusätzlich zum Katalognamen, der Wikidata-QID und der
LAWA-Kennung berücksichtigt sie die OSM-Tags `name`, `name:de`, `name:en`,
`nickname`, `full_name`, `short_name`, `alt_name`, `old_name`,
`official_name`, `loc_name`, `reg_name`, `nat_name` und `int_name`.
Exakte Hauptnamen stehen vor exakten Namensvarianten und Teiltreffern.
Groß-/Kleinschreibung und Akzente werden ignoriert. Die Suche verwendet den
geladenen Web-Index unabhängig von Kartenausschnitt und Zoom, zeigt höchstens
100 Treffer und wechselt bei leerem Suchfeld zur Kartenliste. Für die zusätzlichen
Namen müssen Manifest und Web-Index aus den Gewässerdaten neu erzeugt werden.

## Einzugsgebiete

Optional importierte Einzugsgebiete werden als Flächenanteile im Ringdiagramm und als geografische Teilgebiete auf der vorhandenen Karte angezeigt. Beide Ansichten verwenden dieselben OSM-Identitäten wie der Fahrplan. Datenbeschaffung, Quellenangaben, Grenzen der Zuordnung und Befehle für den Import sind in [docs/catchments.md](docs/catchments.md) beschrieben. Die Zusatzdaten werden erst nach der Flussauswahl geladen; ohne importierte Gebiete bleibt der Abschnitt verborgen.

## Shared diagram styles

The native website build writes content-addressed `diagram-<hash>.css` files
for river and radial diagrams. Upload the complete `site/` tree with its CSS
and matching web client. Direct SVG views resolve the XML stylesheet relative
to the SVG. The viewer fetches each stylesheet once and inserts the rules at
the diagram marker. The admin preview restores inline CSS on demand.
Standalone rendering and data-only builds retain embedded styles.

## Optional compact public export

Run this after the native website build has finished and before upload. Use a
new destination outside the source tree. Leave the source unchanged while the
export runs.

```sh
.venv/bin/python scripts/compact-site.py dist-example/site dist-public
```

The exporter stages the result beside the destination and renames it on
success. It keeps stable URLs for the interactive viewer, SEO pages, tiles
and individual geometries. It omits the global manifest, catalogue and native
publication state, and removes the top-level main_path from river JSON.
The viewer uses web-index.json and resolves relative URLs against manifestUrl
without fetching that file. Keep the original site for admin tools, data
consumers, incremental builds and site refreshes. The export is intended for
the interactive site only.

This optional tool also handles older river SVGs with embedded styles.
Refresh older web clients before exporting. A raw website SVG depends on
its relative CSS file. Use the standalone renderer or the admin preview for
a self-contained copy.

### Optional gzip-only data files

```sh
.venv/bin/python scripts/compact-site.py dist-example/site dist-public-gzip --gzip
```

This variant stores only .gz representations for SVG, JSON, GeoJSON and HTML
under rivers, waterbodies, catalogue-tiles and object-index. URLs in the client
stay unchanged. Use it only on a server configured to serve those requests.
A basic static file server requires the uncompressed export.

For nginx with both the gzip_static and gunzip modules, include the following
in the server block. Ensure location rules do not reject missing original
files with try_files before the gzip handler runs.

```nginx
gzip_static always;
gunzip on;
gzip_vary on;
```

Check a diagram, a tile and an HTML page on staging with both gzip and
identity requests. Verify the original content type, Vary header, gzip
encoding for gzip clients and decoded content for identity clients. Keep the
previous deployment available until these checks pass. The standard upload
script uses rsync deletion and will remove uncompressed originals when
pointed at the gzip-only export.

### Optional read-only filesystem image

To avoid allocating a separate filesystem block for each small data file,
pack a finished, trusted compact export with SquashFS tools. On macOS,
`brew install squashfs` provides both commands. The normal export and
upload do not require these tools.

```sh
.venv/bin/python scripts/pack-site.py dist-public-gzip dist-release.squashfs
unsquashfs -s dist-release.squashfs
```

Choose a new image name outside the source directory. Keep the export
unchanged until packing completes. The cache for mksquashfs is set to
64 MiB. Directory metadata and compression buffers need additional RAM.

The image contains the original paths. To serve it, the host must support
mounting SquashFS read-only and exposing that mount as the web root.
For a jailed web server, arrange the mount on the host if necessary.
Keep the image itself outside the public directory. The standard rsync
upload expects a directory and does not install or mount images.
The gzip-only variant still requires the nginx configuration above.
A plain compact export can also be packed for hosts without gzip_static.

For deployment, mount each version separately, check the website and switch
the web root only after verification. Retain the previous mount for rollback.
An extracted copy again uses separate files and loses the block savings.

## Optional validation

Run `make validate` after generation and before exporting a compressed site.
It reads `BUILD_OUTPUT/site` from the build configuration. Use `SITE` to
select another complete site. The regular build, incremental build and
website refresh never run this check.

Install the [Nu HTML Checker](https://github.com/validator/validator/releases)
as `vnu` on PATH or place its JAR in `var/w3c/vnu.jar` and install a
compatible Java runtime. Set `VNU_JAR` to select a specific JAR and
`JAVA` to select the Java executable. Validation runs locally.

```sh
make validate
make validate SITE=dist-germany/site VNU_JAR=/opt/vnu/vnu.jar
make validate SITE=dist-germany/site SITEMAP_SCHEMAS=var/w3c
```

Nu checks static HTML, CSS and SVG with language detection disabled.
Errors fail the target. For optional sitemap validation, install
`xmllint` and point `SITEMAP_SCHEMAS` at a directory containing
[sitemap.xsd](https://www.sitemaps.org/schemas/sitemap/0.9/sitemap.xsd)
and [siteindex.xsd](https://www.sitemaps.org/schemas/sitemap/0.9/siteindex.xsd).
These checks do not cover JavaScript-generated content or a full WCAG audit.
