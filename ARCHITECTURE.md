# Architektur und Konsolidierungsstand

Stand: September 2026. Dieses Dokument hält die technischen Grenzen fest, an
denen weitere Funktionen und die geplante Karten-Webseite ansetzen sollen.
`README.md` bleibt die Nutzungsanleitung, `PROJECT.md` die ausführliche fachliche
Übergabe und `SONDERFAELLE.md` die Sammlung hydrologischer Sonderfälle.

## Datenfluss

```text
Overpass, gespeicherte OSM-Rohdaten oder regionaler PBF-Extrakt
                  |
                  v
             OsmDataset
                  |
          Graph und Hydrologie
                  |
                  v
             RiverModel
            /     |      \
           v      v       v
         SVG   River-JSON GeoJSON
```

Das `OsmDataset` ist die normalisierte Rohdatenebene mit Nodes, Ways,
Relationen und Koordinaten. Das `RiverModel` enthält die fachlich ausgewertete,
von der Darstellung unabhängige Flusssicht. SVG und GeoJSON sind gleichrangige
Ausgabeformate und dürfen keine voneinander abweichenden hydrologischen
Entscheidungen treffen.

## Stabil zu haltende Verträge

- Wikidata-IDs sind die öffentliche Identität und Basis der Standarddateinamen.
- `RiverModel.main_path` ist intern von der Mündung zur Quelle geordnet, weil
  die Kilometrierung an der Mündung beginnt.
- Die GeoJSON-LineString-Koordinaten stehen dagegen in Fließrichtung von der
  Quelle zur Mündung. `coordinate_order=source_to_mouth` dokumentiert dies.
- River-JSON bleibt ohne Rohkoordinaten erneut als SVG renderbar.
- GeoJSON wird aus `RiverModel` und `OsmDataset` gemeinsam erzeugt. Ein
  River-JSON allein reicht dafür absichtlich nicht aus.
- Die drei SVG-Linkmodi `direct`, `host` und `none` bleiben voneinander
  getrennt. Die spätere Webseite verwendet `host`.
- Browsercode fragt weder Overpass noch die OSM-Editing-API live ab. Er lädt
  vorbereitete Artefakte.

Das River-GeoJSON verwendet `schema_version: 2`. Das erste Feature bleibt der
ermittelte Hauptlauf; zusätzliche `diagram_object`-Features enthalten die
Geometrien der im Diagramm interaktiven Objekte. Jedes dieser Features nennt
seine OSM-Identitäten getrennt als Node-, Way- und Relation-IDs. Die Anwendung
indexiert ausschließlich diese Identitäten und leitet keine Verbindung aus
Labels oder räumlicher Nähe ab. Die Collection-`bbox` beschreibt weiterhin nur
den Hauptlauf und bleibt damit die Grundlage für `fitBounds()` und Manifest.

## Geplante Veröffentlichung

Generierte Dateien gehören nicht in den Quellbaum. Der regionale Batch-Build
verwendet folgende Trennung:

```text
build/                  lokale Zwischenstände, Cache und Prüfberichte
dist/                   vollständig auslieferbarer Stand
  manifest.json
  catalogue.geojson
  build-report.json
  rivers/Q445057/Q445057.svg
  rivers/Q445057/Q445057-embedded.svg
  rivers/Q445057/Q445057.geojson
  rivers/Q445057/river.json
```

Debug-Ausgaben und die komplette Testserie bleiben unter `build/` oder
`test-output/`. Rohdaten werden nicht als Webartefakt veröffentlicht.
`manifest.json` verbindet Namen, QID, Artefaktpfade, Bounding Box sowie
Generator- und Schemaversion; die Webseite darf Dateipfade nicht aus Namen
erraten. Der Generator schreibt Pfade relativ zum Manifest und nimmt nur
explizit übergebene, vollständig validierte Fallverzeichnisse auf.

Der Webvertrag eines Flusses besteht zunächst aus Standalone-SVG, Embedded-SVG,
River-JSON und GeoJSON. Debug- und unverlinkte SVGs dienen der Prüfung und stehen
nicht im Manifest. Das Manifest enthält keinen Laufzeitstempel und bleibt bei
gleichen Eingaben reproduzierbar.

`catalogue.geojson` is the separate spatial discovery index. It contains one
feature per Wikidata ID found in the supplied area data, including waterways
without a rendered diagram. `diagram_available` is derived from the manifest.
The schema and generation rules are documented in [`CATALOGUE.md`](CATALOGUE.md).

The first browser client is a static application using plain HTML, CSS,
JavaScript, and a vendored copy of Leaflet. The generated output directory is
directly deployable on a normal web server. It requires neither server-side code
nor a package manager or build step. See [`WEB.md`](WEB.md).

## Datenquellen

Die Analyse arbeitet nur gegen `OsmDataset`. Dieses Modell wird durch Overpass,
`--osm-input` oder den regionalen `--pbf-input`-Adapter gefüllt. Für einzelne
Flüsse und Entwicklung bleibt Overpass geeignet. Der PBF-Adapter verwendet
beim Build das externe OSS-Werkzeug `osmium-tool`, streamt dessen OSM-XML-Ausgabe
und lässt Hydrologie und Renderer unverändert. Im Browser und auf dem Webserver
wird `osmium` nicht benötigt.

`riverfahrplan-regional-build` uses a broader PBF filter than the Catalogue-only
command. A `RegionalDatasetIndex` is constructed once and creates a bounded
per-QID dataset resembling the current Overpass acquisition: main ways, three
connected-waterway hops, relation identity, complete side-channel relations,
intersecting water areas, and their boundary structures. This avoids scanning
the complete three-state dataset in every graph and hydrology pass. Failed QIDs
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
publishing every QID-linked waterway they contain.

Die OSM-API `relation/{id}/full` kann als gezielter Fallback für eine bekannte
Relation dienen, aber nicht als räumliche Such- oder Massendatenquelle. Ein
PBF-Gebietsextrakt muss mit Puffer verarbeitet werden, damit Flüsse an der
Gebietsgrenze nicht abgeschnitten werden.

## Reviewbefund und Folgearbeiten

Unmittelbar bereinigt wurden generierte `*.egg-info`-Dateien. `analysis/`,
`build/` und `dist/` sind Arbeits- beziehungsweise Ausgabeordner und werden
ignoriert. Eine kleine CI führt pytest und die Bash-Syntaxprüfung aus.

Vor größeren neuen Funktionen sind folgende Umbauten sinnvoll, jeweils als
eigenständige Änderung mit unveränderten Regressionstests:

1. `tests/test_project.py` nach CLI/Pipeline, Hydrologie, QA und SVG aufteilen.
2. `hydrology.py` entlang der bereits erkennbaren Fachbereiche Quellbildung,
   Seitennetze und Passagen zerlegen.
3. `svg_renderer.py` in Layout, Labelplatzierung und SVG-Serialisierung teilen.
4. Den Platzhalter `queries/crossings.overpass` erst mit der Implementierung
   von Querungen vervollständigen; bis dahin bleibt er sichtbar als reservierter
   Vertrag, wird aber nicht in `QUERY_FILES` ausgeführt.
5. Partition or tile `catalogue.geojson` only when measurements with a larger
   area show that the single regional file is too large for the browser.
6. Add an optional curation export, separate from the public `dist/`, for
   structural OSM QA, unlinked named-waterway candidates, and graph-derived
   Wikidata tributary candidates. Preserve OSM object identity, confluence node,
   river kilometre, geometry and provenance so a protected map deployment can
   link to editors without label matching. Keep Wikidata comparison and any
   write operation outside the renderer as an explicit, reviewable workflow.

Nicht empfohlen ist eine große Umschreibung aller drei Bereiche in einem Zug.
Die vorhandenen fachlichen Regressionstests bilden inzwischen wertvolle
Sicherungsnetze und sollten jeden kleinen Modulschnitt einzeln begleiten.
