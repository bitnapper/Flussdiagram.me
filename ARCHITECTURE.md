# Architektur und Konsolidierungsstand

Stand: 23. November 2026. Dieses Dokument hält die technischen Grenzen fest, an
denen weitere Funktionen und die Karten-Webseite ansetzen.
`README.md` bleibt die Nutzungsanleitung, `PROJECT.md` die ausführliche fachliche
Übergabe und `SONDERFAELLE.md` die Sammlung hydrologischer Sonderfälle.

## Datenfluss

Der regionale Rust-Einstieg liest PBFs direkt, hält die indizierte Region und
berechnet Gewässermodelle, Flächenzuordnung und Veröffentlichungen im selben
nativen Build. Python konstruiert dabei kein regionales `OsmDataset` und kein
paralleles Gewässermodell.

Für Einzelgewässer können Python-Helfer Overpass- oder gespeicherte OSM-Daten
beschaffen und normalisieren. Diese Rohdaten gehen an den Rust-Worker; Graph,
Hydrologie, Layout und alle Diagramm-/GeoJSON-Ausgaben entstehen dort.
Gespeichertes River-JSON kann ohne OSM-Erfassung im Rust-Renderer erneut als
SVG ausgegeben werden.

Auch Modelle, Anschlussbestimmung und radiale Diagramme stehender Gewässer
entstehen in Rust. `connected_waterbodies.py` ist nur noch ein Verwaltungshelfer
für vorhandene Artefakte und die Anbindung des nativen Workers. Es gibt keinen
zweiten Python-Radialrenderer. Gewässer behalten eigene Identitäten und
Artefakte unter `waterbodies/<ID>/`.

## Stabil zu haltende Verträge

- `river_id` ist die stabile Identität und Basis der Dateinamen: Wikidata-QID, sonst `R<Relations-ID>` oder `W<Way-ID>`. Eine Wikidata-Zuordnung ist keine Voraussetzung für ein Diagramm.
- `RiverModel.main_path` ist intern von der Mündung zur Quelle geordnet, weil
  die Kilometrierung an der Mündung beginnt.
- Die GeoJSON-LineString-Koordinaten stehen dagegen in Fließrichtung von der
  Quelle zur Mündung. `coordinate_order=source_to_mouth` dokumentiert dies.
- River-JSON bleibt ohne Rohkoordinaten erneut als SVG renderbar.
- GeoJSON wird aus `RiverModel` und `OsmDataset` gemeinsam erzeugt. Ein
  River-JSON allein reicht dafür absichtlich nicht aus.
- Die SVG-Linkmodi `direct`, `standalone`, `host` und `none` bleiben voneinander
  getrennt. Die Webseite verwendet `host`; optionale eigenständige Exporte verwenden `standalone`.
- Browsercode fragt weder Overpass noch die OSM-Editing-API live ab. Er lädt
  vorbereitete Artefakte.

Das River-GeoJSON verwendet `schema_version: 2`. Das erste Feature bleibt der
ermittelte Hauptlauf; zusätzliche `diagram_object`-Features enthalten die
Geometrien der im Diagramm interaktiven Objekte. Jedes dieser Features nennt
seine OSM-Identitäten getrennt als Node-, Way- und Relation-IDs. Die Anwendung
indexiert ausschließlich diese Identitäten und leitet keine Verbindung aus
Labels oder räumlicher Nähe ab. Die Collection-`bbox` beschreibt weiterhin nur
den Hauptlauf und bleibt damit die Grundlage für `fitBounds()` und Manifest.

## Mündung in stehende Gewässer

Liegt der Mündungsknoten innerhalb oder auf dem Rand einer vollständig
vorliegenden stehenden Wasserfläche, wird diese als `mouth_receiver` gewählt.
Das gilt auch, wenn die OSM-Mittellinie eines anderen Flusses innerhalb des
Sees weiterführt. Die Prüfung findet in der Hydrologie statt und gilt deshalb
für alle SVG-Layouts sowie für Overpass-, Rohdaten- und PBF-Eingaben.
Overpass lädt umschließende Wasserflächen über die Feature-Abfrage; der regionale
Adapter übernimmt sie über den Wasserflächenindex.

Geschlossene Ways und aus mehreren Ways zusammengesetzte Multipolygone werden
berücksichtigt. Innenringe sind ausgeschlossen; fehlende Member, fehlende
Koordinaten oder offene Ringe begründen keinen Vorrang vor einem Fließgewässer.
`water=river`, `waterway=riverbank` und Feuchtgebiete sind keine stehenden
Mündungsgewässer. Ein See, den nur der Oberlauf durchquert, ändert das
Mündungsgewässer nicht. Hauptpfad, Kilometrierung und Ereignisreihenfolge bleiben
von dieser Auswahl unberührt.

Bei zeitweise gefüllten Seen oder Stauseen gilt die in OSM gemappte Wasserfläche,
auch mit `intermittent=yes`. Ein aktueller Wasserstand wird nicht abgeleitet.
Bei mehreren passenden Flächen wird deterministisch eine Multipolygon-Relation
vor einem eigenständigen Way gewählt, anschließend ein benanntes Objekt und
schließlich die kleinere OSM-ID innerhalb desselben Objekttyps.

## Altwasser (`water=oxbow`)

Altwasserflächen bleiben im fachlichen River-JSON und im River-GeoJSON samt
Geometrie und OSM-Identität erhalten. Im SVG werden sie ausdrücklich ausgeblendet:
als durchflossene Fläche, Quellgewässer und Mündungsgewässer. Das gilt auch für
Labels, Legenden, Debug-Karten und zusätzliche Abstände. Die Filterung erfolgt
vor der Layoutplanung auf einer Kopie des Modells; Hauptpfad, Kilometrierung und
Ereignisreihenfolge werden nicht geändert.

Ein unabhängig anhand der bestehenden Topologieregeln erkannter `side_stream`
bleibt als Seitenlauf sichtbar und über seine OSM-Identitäten auf der Karte
hervorhebbar. `water=oxbow` allein erzeugt keinen Seitenlauf und unterdrückt
keinen echten Seitenlauf. Eine benachbarte, vom untersuchten Gewässer getrennte
Altwasserfläche wird nicht allein aufgrund räumlicher Nähe als Ereignis ergänzt.

## Veröffentlichung

Generierte Dateien gehören nicht in den Quellbaum. Der regionale Batch-Build
verwendet folgende Trennung:

```text
build/                  lokale Zwischenstände, Cache und Prüfberichte
dist/                   Webartefakte und lokale Build-Diagnosen
  manifest.json
  catalogue.geojson
  web-index.json
  catalogue-tiles/40_204-<Inhaltshash>.geojson
  build-report.json
  rivers/Q445057/Q445057.svg
  # optional: rivers/Q445057/Q445057-standalone.svg
  rivers/Q445057/Q445057.geojson
  rivers/Q445057/river.json
  waterbodies/Q2014443/waterbody.json
  waterbodies/Q2014443/Q2014443.geojson
  waterbodies/Q2014443/Q2014443.svg
```

Debug-Ausgaben und die komplette Testserie bleiben unter `build/` oder
`test-output/`. Rohdaten werden nicht als Webartefakt veröffentlicht.
Das Upload-Skript schließt Build-Reports, Metriken, Renderzustand und private
Einzugsgebiets-Prüfdateien aus. Diese Dateien bleiben lokal für Betrieb und QA;
sie gehören nicht zur Browser-Anwendung. Die genaue Ausschlussliste steht in
`scripts/upload.sh`.
`manifest.json` verbindet Namen, QID, Artefaktpfade, Bounding Box sowie
Generator- und Schemaversion; die Webseite darf Dateipfade nicht aus Namen
erraten. Der Generator schreibt Pfade relativ zum Manifest und nimmt nur
explizit übergebene, vollständig validierte Fallverzeichnisse auf.

Der Webvertrag eines Flusses besteht aus einem Web-SVG (`<ID>.svg`), River-JSON und GeoJSON. Ein eigenständiger Export (`<ID>-standalone.svg`) ist nur bei ausdrücklicher Anforderung Bestandteil des Builds. Debug- und unverlinkte SVGs dienen der Prüfung und stehen
nicht im Manifest. Das Manifest enthält keinen Laufzeitstempel und bleibt bei
gleichen Eingaben reproduzierbar.

`catalogue.geojson` is the separate spatial discovery index. It contains one
feature per river identity found in the supplied area data, including waterways
without a rendered diagram. `diagram_available` is derived from the manifest.
The schema and generation rules are documented in [`CATALOGUE.md`](CATALOGUE.md).

The browser client is a static application using plain HTML, CSS,
JavaScript, and a vendored copy of Leaflet. The generated output directory is
directly deployable on a normal web server. It requires neither server-side code
nor a package manager. A small Python staging step adds content-derived versions
to local asset URLs. See [`WEB.md`](WEB.md).

The client serves B612 Regular and Bold plus Libertinus Serif heading fonts from its own `fonts/` resource directory
with system-font fallbacks. No font CDN or other third-party font service is
part of the runtime path. The host stylesheet applies the selected light or
dark application palette to embedded SVG diagrams; standalone SVG output
remains self-contained and unchanged.

The imprint and privacy notice are plain HTML resources without a JavaScript
dependency. The application header links both pages permanently. The privacy
notice mirrors the actual runtime boundaries: same-origin static artefacts and
fonts, OpenStreetMap tile requests, and lazy Wikidata API requests.

River JSON optionally exposes referenced OSM nodes, ways and relations under
`metadata.osm_objects`. Each record keeps the original tags and the roles that
connect it to the public model. Browser metadata is therefore traceable to its
OSM source without a second Overpass request, while older River JSON remains a
valid input. The generator also persists its non-mutating, per-river QA results
under `metadata.qa_findings`. Stable OSM identities allow the optional browser
Debug view to highlight matching GeoJSON features and construct exact OSM view
and edit links. Branch-local `qa_flags` are displayed by the same view. These
diagnostics never feed back into hydrological classification or geometry.

Wikidata metadata is loaded lazily in the browser only after a river is opened.
The static client caches in-flight and resolved requests by Wikidata ID for
the current session. A failed request is removed from the cache and remains a
non-fatal metadata state, so the static map, diagram and OSM data continue to
work independently. Requests omit credentials and referrer information.
Length, source and mouth claims are normalised from `P2043`, `P885` and `P403`.
Direct tributary and traversed-waterbody counts compare rendered tributaries
and water areas with the selected item's direct `P974` and `P469` statements;
rapids, side streams and distributaries are deliberately outside that count.
Administrative areas deliberately use asymmetric semantics: OSM supplies the
complete set of crossed boundaries, while Wikidata `P131` supplies assignments,
not an exhaustive traversal list. The browser matches only identical QIDs and
reports confirmed, partial, missing, and unverified assignments; it never
treats an unmatched assignment or additional OSM areas as proof of a
discrepancy because the regional model can omit boundary levels and QID links.
The selected watercourse's Wikidata tributary orientation (`P3871`) is
compared with `mouth_receiver.bank`, which is derived from OSM topology and
the receiving Way's downstream node order. The browser accepts a direct
`P3871` value, the qualifier on its `P403` mouth statement, and the
qualifier on the matching `P974` statement of the already loaded mouth
receiver. Only the explicit left-bank
(`Q27834806`) and right-bank (`Q25303601`) items are normalised; unknown or
ambiguous values are reported rather than guessed.
Area and volume claims from `P2046` and `P2234` use a small explicit unit
table. Unknown units retain their amount and QID; they are never guessed or
included in an OSM comparison. Waterbody models expose calculated `area_m2` and
`perimeter_m`; volume tags and capacity require distinct interpretation. Water-area
fact comparison uses the unrounded calculated area and converted Wikidata claims;
display values round upward to at most two decimal places.
Related source and mouth labels and the mouth receiver's tributary qualifiers
use one bounded follow-up request and fall back to linked QIDs if that request
fails. Length comparison supports metre and
kilometre values, exposes a documented five-percent display threshold and never
feeds its result back into hydrological classification or geometry.
The same normalisation step exposes the LAWA waterbody identifier from `P3866`
and at most one best-rank `P18` image. A separate session-cached Commons API
request resolves the thumbnail, creator, licence, and file-description URL.
Only text and HTTPS links from the returned attribution markup enter the
document. The lazy preview remains non-fatal if either metadata or media loading
fails. Both requests omit referrer information, and the privacy notice names
the Commons API and Wikimedia media host. The metadata link bar constructs its
Wikidata, Wikipedia, and Commons symbols as inert inline SVG and therefore adds
no external icon request.

The complete spatial Catalogue remains available for QA and tooling. The browser
loads a compact Web index at start-up and clipped catalogue tiles for the visible
viewport from zoom level 13. It deduplicates rivers that cross tile borders and
loads detailed River GeoJSON, River JSON and SVG only after selection. This
requires no relational database.

## Datenquellen

Die Analyse arbeitet nur gegen `OsmDataset`. Dieses Modell wird durch Overpass,
`--osm-input` oder den regionalen `--pbf-input`-Adapter gefüllt. Für einzelne
Flüsse und Entwicklung bleibt Overpass geeignet. Der PBF-Adapter verwendet
beim Build das externe OSS-Werkzeug `osmium-tool`, streamt dessen OSM-XML-Ausgabe
und lässt Hydrologie und Renderer unverändert. Im Browser und auf dem Webserver
wird `osmium` nicht benötigt.

`flussdiagramme-regional-build` uses a broader PBF filter than the Catalogue-only
command. A `RegionalDatasetIndex` is constructed once and creates a bounded
per-waterway dataset resembling the current Overpass acquisition: main ways, three
connected-waterway hops, relation identity, complete side-channel relations,
intersecting water areas, and their boundary structures. This avoids scanning
the complete three-state dataset in every graph and hydrology pass. Failed waterway identities
are isolated in `build-report.json`; successful artefacts still form a valid
partial manifest and static site.

Before per-river rendering, the regional build performs a single Structural QA
pass over the indexed Waterway relations. Build-report schema 2 stores its
machine-readable summary and findings, including stable QID and OSM object
identity, independently of render success. The pass is offline, linear in the
selected relation members, and never changes inferred topology or source data.

An optional `--region-bbox` restricts the default regional batch and spatial
Catalogue by testing actual river segments. It is a publication selector, not
a geometry clip: selected rivers keep their complete course from the supplied
PBF extracts. This allows buffered or neighbouring source extracts without
publishing every waterway they contain.

Die OSM-API `relation/{id}/full` kann als gezielter Fallback für eine bekannte
Relation dienen, aber nicht als räumliche Such- oder Massendatenquelle. Ein
PBF-Gebietsextrakt muss mit Puffer verarbeitet werden, damit Flüsse an der
Gebietsgrenze nicht abgeschnitten werden.

## Einzige Build-Implementierung

Rust verantwortet Graphaufbau, Hydrologie, Flächenzuordnung, Layout, SVG,
GeoJSON, Katalog und native Veröffentlichung einschließlich inkrementeller
Wiederverwendung. Python enthält keine unabhängigen Referenzalgorithmen mehr.

Python übernimmt OSM-/Overpass-Erfassung für Einzelgewässer, die lokale
Admin-Oberfläche, Wikidata-/GKZ- und Höhenwerkzeuge sowie Betriebshelfer.
Native Adapter transportieren Daten und prüfen Antwortschemata und Artefakte;
sie berechnen kein zweites Gewässermodell oder Layout.

Die früheren Migrationspläne und Paritätsberichte dokumentieren historische
Zwischenstände. Tests prüfen feste Topologien, konkrete Gewässereigenschaften,
SVG-Struktur und native Integrationen statt Python/Rust-Parität.
