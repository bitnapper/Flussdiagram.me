# Flussdiagram.me – World Wide Waterways

Werkzeug mit Rust-Verarbeitung und Python-Hilfsprogrammen zur Erzeugung eines eigenständigen schematischen SVG-Flussfahrplans aus OpenStreetMap-Daten. Standard-Testfall ist die [Oder](https://flussdiagram.me/#wikidata=Q445057) (`Q445057`).

Die veröffentlichte Kartenanwendung heißt **Flussdiagram.me – World Wide Waterways**. Ihre kanonische Adresse ist [flussdiagram.me](https://flussdiagram.me/); [www.flussdiagram.me](https://www.flussdiagram.me/) ist eine gleichwertige Subdomain. Das Python-Paket und der Hauptbefehl heißen `flussdiagramme`.

Die technischen Modulgrenzen, Ausgabeformate und die Vorbereitung der
Karten-Webseite sind in [`ARCHITECTURE.md`](ARCHITECTURE.md) festgehalten.

## Installation für einzelne Gewässer

Für eine benutzerweite Installation der CLI eignet sich `pipx`. Für die Diagrammerzeugung brauchst du zusätzlich den unten beschriebenen Rust-Worker.

```bash
git clone git@github.com:bitnapper/Flussdiagram.me.git
cd Flussdiagram.me
pipx install .
```

The installed wheel contains the default Overpass queries and the complete
static web client. The commands therefore do not depend on the cloned
repository after installation. In a source checkout the default cache remains
`cache/`; an installed wheel uses
`$XDG_CACHE_HOME/flussdiagramme` or
`~/.cache/flussdiagramme`.

## Rust-Worker für die Einzelgewässer-CLI

`flussdiagramme` verwendet standardmäßig das native Rust-Backend. Das Python-Wheel
enthält das Rust-Binary nicht. Im Quellcheckout bauen:

```bash
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

Die CLI sucht zuerst den mit `--rust-command` angegebenen ausführbaren Worker,
sonst das Release-Binary im Quellcheckout und danach
`flussdiagramme-catalogue-geometry` in `PATH`. Für eine pipx-/Wheel-Installation
das Binary in `PATH` installieren oder den Pfad explizit angeben:

```bash
flussdiagramme Q445057 --rust-command "$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry"
```

Ohne Worker bricht die CLI vor dem Download ab. Hilfe funktioniert ohne Worker.
Graphaufbau, Hydrologie, Layout und Veröffentlichung laufen ausschließlich in Rust.
Die früheren Python-/Compare-Backends wurden entfernt. Beim direkten Aufruf
der CLI muss der Worker bereits vorliegen. `make setup`, `make build`,
`make incremental` und `make website` rufen Cargo für den lokalen Worker auf.

## Plattenbelegung messen

`make size` untersucht den konfigurierten Buildordner (`BUILD_OUTPUT`).
Die Messung liest nur Dateimetadaten. Für vergleichbare Ergebnisse den
Build vorher abschließen und während der Messung keine Dateien ändern.

```bash
make size
make size OUTPUT=dist-dach/site
make size OUTPUT=dist-dach ARGS=--json > dach-groesse.json
```

Die beiden Tabellen gruppieren dieselben Dateien nach Verwendungszweck und
Dateiendung. **Logisch** summiert die Dateigrößen aller Pfade. **Einmalig**
zählt jede Datei anhand von Gerät und Inode nur einmal. **Belegt** summiert
die zugehörigen Dateiblöcke (`st_blocks × 512`). Hardlinks zwischen
`site/` und Arbeitsordner zählen zuerst zur Website. Die Arbeitsdaten
zeigen damit den zusätzlichen Platzbedarf. Der Wert für die Website umfasst
auch lokale Indizes und Zustandsdateien und kann vom Upload abweichen.

Verzeichnismetadaten, symbolische Links und Sonderdateien bleiben außen vor.
Bei APFS-Klonen, Snapshots und Links außerhalb des Messordners kann der
beim Löschen frei werdende Platz abweichen. Die JSON-Ausgabe enthält exakte
Bytezahlen. Die bisherige Website-Analyse mit
`scripts/analyze-build-size.py` bleibt ohne `--disk` unverändert.

## Lokale Verwaltungsoberfläche

`flussdiagramme-admin` liest den Buildordner aus `config/build.local.conf`.
Mit `flussdiagramme-admin --output dist-dach` kannst du ihn ausdrücklich angeben.
Der Befehl öffnet eine nur lokal erreichbare
Oberfläche für vorhandene Builds: Fehler und Prüfberichte auf Karte und Liste,
Gewässeransicht, SVG-Vorschauen sowie Wikidata- und GKZ-Exporte mit
Auftragsprotokollen. Ergebnisse liegen separat; der vorhandene Build bleibt erhalten.
Zusätzliche Prüftabellen lassen sich mit `--report datei.csv` oder
`--report datei.json` laden. [Bedienung und Umfang](docs/admin-console.md).

## Installation der Betriebshelfer

Die [Werkzeugübersicht](docs/werkzeuge.md) nennt die Voraussetzungen für Build,
Datenaufbereitung, Tests und Veröffentlichung.

`pip install .` installiert CLI, Admin-Oberfläche sowie Overpass-, Wikidata-,
GKZ- und Höhenwerkzeuge. Der Rust-Worker wird separat gebaut und bereitgestellt.
Das Paket enthält keinen Python-Flussgraphen und keinen Python-Renderer.
NetworkX ist ausschließlich im Entwicklungs-Extra für synthetische Testdaten
enthalten und wird für den Betrieb nicht installiert.

## Installation für die Entwicklung

```bash
git clone git@github.com:bitnapper/Flussdiagram.me.git
cd Flussdiagram.me

make setup && . .venv/bin/activate
python -m pip install -e '.[dev]'
```

`make setup` richtet die lokale Python-Umgebung ein und baut den Rust-Worker.
Der zweite Teil der Befehlszeile aktiviert die Umgebung im aktuellen Terminal
und macht die installierten CLI-Befehle direkt verfügbar.

Vor dem Kompilieren prüft `make setup` die externen Werkzeuge. Mit `make check-tools`
kannst du die Prüfung separat ohne Installation ausführen. Für abweichende
Build-Einstellungen verwende beispielsweise `make check-tools CONFIG=config/test.conf`.
Die Einrichtung bricht ab, wenn `cargo` oder `rustc` fehlt oder nicht startet.
Auch `osmium` und bei aktiviertem Einzugsgebietsimport `ogr2ogr` werden mit
`--version` gestartet. Probleme damit meldet die Prüfung als Hinweis.
Für weitere [Werkzeuge](docs/werkzeuge.md) gibt es Hinweise, abhängig von
der Konfiguration für Browserdiagramme und Einzugsgebiete. Die Prüfung
kontrolliert bei Apprise nur die Verfügbarkeit des Befehls.

## Regionalen Build einrichten

Der regionale Build rendert Diagramme standardmäßig im Browser. Installiere
dafür einmalig das Rust-Ziel mit `rustup target add wasm32-unknown-unknown`.
Für statische SVG-Dateien genügt `BUILD_BROWSER_DIAGRAMS=0` in `config/build.local.conf`.

Die vollständige Einrichtung mit Python-Umgebung, Rust-Worker, lokaler Konfiguration und PBF-Download steht in [REGIONAL.md](REGIONAL.md#einrichtung-im-checkout).

## Nutzung

```bash
flussdiagramme Q445057
```

Ohne explizites `--svg-output` wird der Dateiname aus der Wikidata-ID gebildet. Der normale Lauf schreibt daher `Q445057.svg`, mit `--debug` entsteht `Q445057-debug.svg`. `--svg-output` bleibt für frei gewählte Namen und Pfade verfügbar. Das neutrale Modell wird weiterhin standardmäßig als `river.json` gespeichert.

Während des Laufs werden Query, Cache-Status, Overpass-Endpunkt und Verarbeitungsschritte angezeigt. Mit `--quiet` lässt sich diese Ausgabe abschalten; `Ctrl-C` bricht einen laufenden Abruf sauber ab.

Die Standardreihenfolge der Overpass-Endpunkte beginnt mit:

```text
https://overpass-api.de/api/interpreter
```

Weitere Endpunkte werden nur als Fallback verwendet.

Cache neu laden:

```bash
flussdiagramme Q445057 --refresh-cache
```

Cache vollständig umgehen:

```bash
flussdiagramme Q445057 --no-cache
```

Vorhandene Rohdaten ohne Netzwerk verarbeiten:

```bash
flussdiagramme Q445057 --osm-input cache/oder-osm.json
```

Ein bereits berechnetes River-Modell kann ohne OSM-Auswertung, Cachezugriff oder Overpass-Abfrage erneut gerendert werden:

```bash
flussdiagramme --river-json-input river.json --debug
```

Auch dabei stammt der Standardname des SVG aus der im River-JSON gespeicherten Wikidata-ID.

`--osm-input` und `--osm-output` bezeichnen OSM-/Overpass-Rohdaten mit Nodes, Ways und Relationen. `--river-json-input` und `--river-json-output` bezeichnen dagegen das daraus berechnete neutrale River-Modell. Die bisherigen Namen `--input-json`, `--save-osm-json` und `--json-output` bleiben als rückwärtskompatible Aliase erhalten.

### GeoJSON für die Kartenansicht

Die tatsächlich ermittelte Geometrie des Hauptlaufs kann ohne weitere
Overpass-Abfrage zusammen mit SVG und River-JSON ausgegeben werden:

```bash
flussdiagramme Q445057 --geojson-output Q445057.geojson
```

Der Export verbindet den fachlich ausgewerteten `main_path` mit den bereits im
`OsmDataset` vorhandenen Node-Koordinaten. Die LineString-Koordinaten laufen in
Fließrichtung von der Quelle zur Mündung; `bbox`, Wikidata-ID, Name,
Quell-/Mündungsnode, Länge und passende OSM-Wasserwegrelations-IDs werden als
Metadaten mitgegeben. Ab `schema_version: 2` folgen auf den Hauptlauf zusätzlich
als `diagram_object` typisierte Geometrien für sichtbare Ereignisse, Nebenarme,
durchflossene Gewässer, Quellarme sowie Quell- und Mündungsgewässer. Sie tragen
explizite `osm_node_ids`, `osm_way_ids` und `osm_relation_ids`, damit die
Webanwendung Diagramm und Karte ohne Namens- oder Positionsvergleich verbinden
kann. Die `bbox` bleibt auf den Hauptlauf bezogen.

Ein reines River-JSON enthält absichtlich keine OSM-Rohkoordinaten. Deshalb kann
`--geojson-output` nicht mit `--river-json-input` kombiniert werden. Für einen
netzwerkfreien Export werden stattdessen gespeicherte Rohdaten verwendet:

```bash
flussdiagramme Q445057 \
  --osm-input cache/oder-osm.json \
  --geojson-output Q445057.geojson
```

Unbenannte Zuflüsse werden im SVG standardmäßig nicht gezeichnet. Für die Datenanalyse bleiben sie weiterhin im neutralen River-JSON erhalten. Zum Einblenden:

```bash
flussdiagramme Q445057 --show-unnamed-tributaries
```

Fischpässe (`waterway=fish_pass`) bleiben ebenfalls im River-Modell erhalten, werden aber unabhängig von ihrem Namen standardmäßig nicht gezeichnet. Sie lassen sich mit eigener Linienklasse und einem Vektorsymbol zuschalten:

```bash
flussdiagramme Q445057 --show-fish-passes
```

Die Legende ist standardmäßig ausgeschaltet. Sie wird nur auf Wunsch erzeugt:

```bash
flussdiagramme Q445057 --legend
```

### Quellgewässer

Beginnt der ermittelte Hauptlauf an einem Node auf einer kartierten Wasserfläche, wird diese als Quellgewässer dargestellt. Berücksichtigt werden geschlossene Ways und Multipolygon-Relationen mit `natural=water` oder `water=*`. Flussflächen mit `water=river` sowie dem älteren `waterway=riverbank` sind ausgeschlossen, da sie nur das Flussbett des Hauptlaufs beschreiben. Auch bloß anschließende lineare Wasserwege und Dämme werden nicht als Quellgewässer interpretiert. Dadurch erscheint beispielsweise beim Rehberger Graben der Oderteich, ohne bei der Oker deren eigene Flussfläche als Quelle anzuzeigen.

Das River-JSON enthält das erkannte Objekt unter `source_waterbody`. Im SVG erscheint das Quellgewässer als nach oben offene untere Ovalhälfte; der Hauptfluss beginnt am tiefsten Punkt ihres unteren Randes und läuft nicht durch die Gewässerfläche. Die optionale Legende verwendet dasselbe Symbol. Im Debugmodus verlinkt die Infobox des Quellpunkts den OSM-Way beziehungsweise die OSM-Relation. Unbenannte oder mehrere konkurrierende Wasserflächen werden nur als QA-Hinweis auf der Konsole ausgegeben, nicht im SVG.

### Entstehung aus Quellflüssen

Liegt am oberen Ende keine geeignete Wasserfläche, prüft das Modell, ob dort mindestens zwei gerichtete, eigenständige und benannte Gewässer in den Hauptfluss münden. Zusammengehörige Way-Teilstücke werden dabei über ihre Wasserweg-Relation gruppiert; ohne Relation dient der durchgängige Name als Identität. Die Quellflüsse werden nicht willkürlich als linker oder rechter normaler Zufluss behandelt, sondern gleichrangig als zwei diagonale Arme oberhalb des mit `Entstehung` bezeichneten Zusammenflusses gezeichnet. Ihr Chevronmuster läuft zum Zusammenfluss. Die Kilometrierung des Hauptflusses endet am Zusammenfluss und umfasst nicht die Längen der Quellflüsse.

Eine Wasserfläche hat Vorrang vor dieser Erkennung. Trägt außerdem auch nur einer der anschließenden Kandidaten denselben Namen oder dieselbe Wikidata-ID wie der Hauptfluss, gilt er als mögliche Fortsetzung des Hauptlaufs: Dann wird keine Entstehung aus gleichrangigen Quellflüssen angenommen und ein QA-Hinweis ausschließlich auf der Konsole ausgegeben. So bleibt eine unvollständige oder falsch ausgezeichnete Hauptfluss-Relation von einem echten Zusammenfluss unterscheidbar.

Im River-JSON steht die Unterscheidung in `source_kind` (`point`, `waterbody` oder `confluence`). Bei einer Entstehung enthält `source_branches` die Namen, Way- und Relations-IDs, Wikidata-IDs und weitere verfügbare Attribute der Quellflüsse; das Ereignis am oberen Endpunkt hat den Typ `formation`. Referenzfall ist die Oker: Große und Kleine Oker enden gerichtet am Beginn der Oker-Relation und werden als gleichrangige Quellflüsse dargestellt.

Für die Hauptlauf-Auswahl haben explizite Rollen der Wasserweg-Relation Vorrang vor Tags am einzelnen Way. Ein Relationsmitglied mit `role=side_stream`, `role=anabranch` oder `role=tributary` gehört daher auch dann nicht zum Hauptgraphen, wenn der Way selbst dieselbe Wikidata-ID wie der Hauptfluss trägt.

`waterway=flowline` wird als reguläre hydrologische Verbindung berücksichtigt, insbesondere für den Verlauf durch Seen und Stauseen. `waterway=pressurised` wird nur dann in den Hauptgraphen aufgenommen, wenn der Way bereits durch die Ziel-Wikidata-ID oder die Hauptflussrelation als Teil des Zielgewässers identifiziert ist. Damit kann ein Hauptfluss durch Druckleitungen oder Druckstollen fortgesetzt werden, ohne beliebige angeschlossene Rohrleitungen als normale Zu- oder Abflüsse zu behandeln. Referenzfälle sind die Oder in der Odertalsperre mit den Hauptrelations-Ways `282387085`, `1299443559`, `310689869` und `310685316` sowie die Söse am Node `11460875414`: Dort geht der Relations-Way `265083800` (`flowline`) ohne Abbruch in den unterirdischen, als `river` getaggten Pipeline-Way `42802326` über.

### Testserie rendern

`scripts/render-test-series.sh` rendert zehn überschaubare Testgewässer jeweils als direkt verlinktes Standalone-SVG, Debug-SVG, Embedded-/Host-SVG und unverlinktes SVG. Für `Q445057` heißen die Dateien entsprechend `Q445057-standalone.svg`, `Q445057-debug.svg`, `Q445057.svg` und `Q445057-unlinked.svg`. Der Standalone-Lauf erzeugt zusätzlich `Q445057.geojson`. SVGs, GeoJSON, das gemeinsame River-JSON und die Logdateien landen standardmäßig getrennt nach Gewässer unter `test-output/`; `summary.tsv` zeigt auf einen Blick, welche Läufe erfolgreich waren.

```bash
scripts/render-test-series.sh
scripts/render-test-series.sh --refresh-cache
scripts/render-test-series.sh --output-dir /tmp/river-tests
```

Ohne `--refresh-cache` werden vorhandene Query-Caches verwendet und fehlende Daten geladen. Mit der Option wird jedes Gewässer beim Standalone-Lauf frisch abgerufen. Debug-, Embedded- und unverlinkter Lauf lesen anschließend dasselbe gerade berechnete `river.json`; sie erzeugen daher keine zusätzliche Overpass-Abfrage. Fehler eines einzelnen Testfalls brechen die Serie nicht ab, führen aber zu einem von null verschiedenen Exitstatus am Ende.

The test series creates two indexes:

- `test-output/manifest.json` contains only waterways for which the standalone
  SVG, web SVG, River JSON, and GeoJSON were generated successfully;
- `test-output/catalogue.geojson` contains every QID-linked waterway found in
  the OSM data already loaded. `diagram_available` indicates whether the
  manifest contains a matching diagram.

Debug and unlinked SVGs are test variants rather than web artefacts. The
standalone run stores its OSM source data as `osm.json` and reuses it for the
catalogue, so this step does not add another Overpass request.

For a regional catalogue, a local `.osm.pbf` extract can be processed with
`osmium-tool` instead. PBF-only input now selects Rust automatically; the worker
must be available in the checkout release directory, on PATH, or through
`--rust-command`. JSON/mixed inputs also use Rust. This avoids an area-wide
series of Overpass requests:

```bash
flussdiagramme-catalogue \
  --pbf-input data/harz.osm.pbf \
  --manifest test-output/manifest.json \
  --output test-output/catalogue.geojson
```

After the diagram cases and manifest have been generated, this command also
copies the static web client and prepares the existing output directory for a
normal web server:

```bash
scripts/build-regional-site.sh data/harz.osm.pbf test-output
```

See [`CATALOGUE.md`](CATALOGUE.md) for extraction scope, boundary handling, and
the optional `--osmium-command` setting.

Wenn `uv` verfügbar ist, startet das Skript ausdrücklich `uv run --project ...`.
Ohne `uv` verwendet es zuerst `.venv/bin/flussdiagramme` aus dem Repository und
danach gegebenenfalls ein global installiertes `flussdiagramme`; dabei wird
`PYTHONPATH` auf das lokale `src/`-Verzeichnis gesetzt. In allen Fällen wird der
ausgecheckte Projektstand ausgeführt und nicht versehentlich der Python-Code
einer älteren Installation.

Die Liste steht direkt am Ende des Skripts im Format
`slug|Wikidata-ID|Anzeigename` und kann dort leicht geändert werden. Enthalten
sind Oder (Harz), Oker, Sieber, Söse, Radau, Ecker, Ilse, Rehberger Graben,
Sieberstollen und Grünhirscher Stollen.

### Web-Manifest

Das versionierte Manifest ist der Einstiegspunkt für eine Karten-Webseite. Es enthält pro Fluss QID, Namen, Länge, Quelltyp, Bounding Box, OSM-Relations-IDs, GeoJSON-Schemaversion und explizite relative Pfade zu den vier Webartefakten. Der Browser muss daher weder Dateinamen erraten noch OSM oder Overpass abfragen.

Ein Manifest kann unabhängig von der Testserie aus bereits vollständig gerenderten Fallverzeichnissen erzeugt werden:

```bash
flussdiagramme-manifest \
  --output test-output/manifest.json \
  test-output/oder \
  test-output/oker
```

Alle Artefaktpfade werden relativ zum Verzeichnis des Manifests geschrieben. Die Einträge werden nach Wikidata-ID sortiert; doppelte QIDs, fehlende Dateien, ungültige Bounding Boxes und voneinander abweichende QIDs in River-JSON und GeoJSON führen zu einem Fehler. Das Manifest enthält absichtlich keinen Erzeugungszeitpunkt, damit dieselben Eingaben eine unveränderte Datei ergeben.

### Spatial river catalogue

The catalogue supports waterway discovery in the future overview map and is
deliberately separate from the artefact manifest. It can merge any number of
stored OSM/Overpass JSON files:

```bash
flussdiagramme-catalogue \
  --osm-input test-output/oder/osm.json \
  --osm-input test-output/oker/osm.json \
  --manifest test-output/manifest.json \
  --output test-output/catalogue.geojson
```

Exactly one GeoJSON feature is emitted per Wikidata ID. Missing referenced ways,
relations, or nodes are exposed as `geometry_complete: false`. The detailed
format and regional PBF integration are described in
[`CATALOGUE.md`](CATALOGUE.md).

### Regional offline build

One command can reuse multiple neighbouring PBF extracts, render every
QID-linked waterway that can be processed, create the indexes and build report,
and copy the static browser client:

```bash
flussdiagramme-regional-build \
  --rust-command /absolute/prefix/bin/flussdiagramme-catalogue-geometry \
  --runtime-config /absolute/runtime.json \
  --pbf-input ../var/pbf/niedersachsen-latest.osm.pbf \
  --pbf-input ../var/pbf/sachsen-anhalt-latest.osm.pbf \
  --pbf-input ../var/pbf/thueringen-latest.osm.pbf \
  --region-bbox 9.8,51.3,11.7,52.1 \
  --output dist
```

Rust is the default. Install the [native runtime](docs/native-runtime-profile.md)
and provide its GEOS/PROJ configuration before building. Publish only `dist/site/`.
Make and the Admin interface use this same Rust build. Set `BUILD_ENGINE=rust`
in existing configurations; backend selectors for Python and Compare were removed.

Individual failures are recorded in `dist/build-report.json` without stopping
the remaining rivers. A smaller validation run can repeat `--wikidata-id` for
selected cases. `--region-bbox` limits the default batch and Catalogue to
waterways crossing a publication rectangle while retaining their complete PBF
geometry. Details, output layout, strict exit behaviour, and resource
considerations are documented in [`REGIONAL.md`](REGIONAL.md).

### Static web application

The test-series output is a complete static website: the script copies the
plain HTML, CSS, JavaScript, and locally bundled Leaflet files beside the
generated indexes and river directories. The whole `test-output/` directory can
therefore be copied to an ordinary web server without a build step or
server-side code.

From the configured minimum zoom (default 13), the overview loads Catalogue tiles for the viewport. Selecting a river loads its compressed model and GeoJSON together. The browser renders the SVG on demand by default.

For a local preview:

```bash
python3 -m http.server --directory test-output 8000
```

Open `http://localhost:8000/`. Deployment layout, configuration, interaction
flow, and dependency choices are documented in [`WEB.md`](WEB.md).

### Layout-Presets

Der Renderer verwendet standardmäßig das kompaktere Preset `compact`. Das bisherige breite Layout bleibt als `wide` verfügbar:

```bash
flussdiagramme Q445057 --layout-preset wide
```

| Preset | SVG-Breite | Hauptachse x | normale Astlänge | kurzer Seitenarm | halbe Breite Mündungsgewässer |
|---|---:|---:|---:|---:|---:|
| `compact` (Standard) | 800 | 400 | 75 | 35 | 90 |
| `wide` | 1500 | 750 | 150 | 70 | 120 |

Die Werte sind zentral in `SVG_LAYOUT_PRESETS` in `src/flussdiagramme/svg_renderer.py` definiert. Dort kann ein Preset angepasst oder ein weiteres benanntes Preset ergänzt werden; die CLI übernimmt die verfügbaren Namen automatisch. Die vertikale Diagrammhöhe und die metrische `y(km)`-Skalierung werden von diesen horizontalen Presets nicht verändert.

### Vertikale Punktverteilung

Standardmäßig verwendet der Renderer eine fahrplanartige gleichmäßige Verteilung: Jede unterschiedliche sichtbare Position auf dem Hauptlauf erhält denselben vertikalen Abstand zur nächsten. Dazu gehören Quelle beziehungsweise Entstehung, Mündung, Wegmarken, Zu- und Abflussanschlüsse sowie alle Ports von Seitennetzen. Mehrere Objekte am exakt selben Flusskilometer bleiben am selben Punkt. Ausgeblendete unbenannte Zuflüsse reservieren keinen Platz. Die tatsächlichen Flusskilometer bleiben unverändert in Modell, Debugdaten und Beschriftungen erhalten.

Die frühere längenproportionale Darstellung bleibt verfügbar:

```bash
flussdiagramme Q445057 --vertical-scale proportional
```

| Wert | Wirkung |
|---|---|
| `uniform` (Standard) | gleicher Abstand zwischen allen unterschiedlichen sichtbaren Hauptlaufpunkten |
| `proportional` | Abstand linear proportional zur Entfernung entlang des Hauptlaufs |

Das SVG dokumentiert den gewählten Modus zusätzlich mit `data-vertical-scale="uniform"` beziehungsweise `data-vertical-scale="proportional"` am Wurzelelement. Die Erkennung physisch kurzer Seitennetze bleibt von der Darstellungsskala unabhängig, damit diese weiterhin die kompakte horizontale Ausladung des Layout-Presets verwenden.

### CSS-Vorlage

Beim regulären Website-Build verwenden die Flussdiagramme ein gemeinsames
Stylesheet aus `src/flussdiagramme/styles/default.css`. Stillgewässer verwenden
`src/flussdiagramme/styles/radial.css`. Der Rust-Worker erzeugt
`diagram-<hash>.css` direkt im Buildordner und verlinkt die Dateien in
`site/`. Arbeitskopie und Website können dieselbe SVG-Datei per Hardlink
verwenden. Bei der Veröffentlichung muss das vollständige Verzeichnis
`site/` einschließlich der CSS-Dateien übertragen werden. Ein zusätzlicher
Export oder eine spezielle Webserver-Konfiguration ist dafür nicht nötig.

Die Admin-Konsole bettet die Regeln beim Abruf eines Diagramms wieder ein.
Auch einzeln mit `flussdiagramme` gerenderte SVGs enthalten standardmäßig
das CSS. Eine isoliert kopierte SVG-Datei aus dem Website-Build benötigt
das relative Stylesheet. Bestehende Builds behalten ihr ursprüngliches
Format bis zum nächsten Rendern.

Die Darstellung von Seen, Talsperren und anderen Wasserflächen wird am Anfang
der Vorlage über die Variablen `--water-area-fill`,
`--water-area-fill-opacity`, `--water-area-stroke`,
`--water-area-stroke-opacity` und `--water-area-stroke-width` gesteuert. Die
Standardfüllung ist halbtransparent; der deutlich dünnere Rand bleibt voll
deckend. Die abweichende gestrichelte Darstellung von Stromschnellen wird
davon nicht überschrieben.

Eine alternative Vorlage wird mitgegeben über:

```bash
flussdiagramme Q445057 --stylesheet mein-stil.css
```

Eine alternative Datei ersetzt das vollständige Standard-Stylesheet und sollte daher alle benötigten Klassen definieren. Die Standardvorlage wird als Paketdatei mitinstalliert.

Alternativ kann das SVG mit einem Pfad oder einer URL auf ein externes Stylesheet
verweisen, ohne dessen Inhalt einzubetten:

```bash
flussdiagramme Q445057 --stylesheet-reference river.css
flussdiagramme Q445057 --stylesheet-reference https://example.org/river.css
```

`--stylesheet` und `--stylesheet-reference` schließen sich gegenseitig aus. Im
Referenzmodus muss der Pfad aus Sicht des SVG-Dokuments auflösbar beziehungsweise
die URL erreichbar sein; das erzeugte SVG ist dann nicht mehr vollständig
eigenständig.

### Debug-Modus

Zum Abgleich der Darstellung mit OpenStreetMap kann das SVG mit OSM-IDs erzeugt werden:

```bash
flussdiagramme Q445057 --debug
```

Im Debug-Modus erhält jedes Ereignis- und Astlabel ein kleines anklickbares `ⓘ`. Der Klick öffnet eine Infobox über dem Diagramm. Sie enthält die OSM-Node-/Way-/Relations-IDs, bei Seitennetzen alle Hauptlaufanschlüsse mit der Rolle `outlet` oder `inlet` sowie Rohinformationen wie `waterway=*`, `ref=*`, Namensherkunft und vorhandene QA-Kennzeichen. Ein Klick auf `×` oder den abgedunkelten Hintergrund schließt die Box wieder.

Die Infobox verwendet ausschließlich SVG-Anker und den CSS-Selektor `:target`; sie benötigt weder JavaScript noch externe Laufzeitdaten. Die umfangreichen Debug-Angaben bleiben dadurch aus den normalen Labels und aus deren Kollisionsberechnung heraus.

Normale Zu- und Abflüsse berücksichtigen passende `type=waterway`-Relationen bereits aus dem vorhandenen Relationskörper der Anschlussabfrage. `name=*` am direkt einmündenden Way hat Vorrang; fehlt es dort, dient `name=*` der Relation als Label. Das Debug-SVG verlinkt weiterhin Way und Relation, enthält aber keinen zusätzlichen QA-Text.

Stattdessen erscheint während der normalen Konsolenausgabe beispielsweise `QA-Hinweis: Zufluss 'Relationsbach': OSM-Way 200 ohne name=*; Name aus OSM-Relation 901`. Das ist ein Prüfhinweis, kein automatisches Urteil über einen OSM-Fehler: Eine zentrale Namensangabe auf der Wasserweg-Relation kann beabsichtigt und ausreichend sein. Wie alle Statusmeldungen wird er mit `--quiet` unterdrückt.

Im River-JSON dokumentieren `name_source = way|relation` und `qa_flags = [name_from_relation_missing_way_name]` die Herkunft maschinenlesbar. Dafür wird weder der weitere Verlauf des Zuflusses noch eines seiner Untergewässer geladen oder dargestellt.

Nur das kleine Info-Symbol und die eigentlichen OSM-Bezeichner innerhalb der Infobox sind klickbar. Namen, Kilometerangaben und reguläre Beschriftungen bleiben normaler Text.

Der Debug-Modus verändert weder Klassifikation noch Geometrie. Er ergänzt ausschließlich Identifikatoren und Rohinformationen in der SVG-Ausgabe.

### Standalone-, Embedded- und Linkmodus

Der normale Modus zeigt die Überschrift und verlinkt Namen von Zu-, Abflüssen, Seitennetzen und Quellflüssen mit bekannter Wikidata-ID direkt relativ auf `Q1234.svg`. Der Linkmodus wird mit `--waterway-link-mode direct|host|none` gewählt; ohne Option gilt `direct`.

```bash
flussdiagramme Q445057 --waterway-link-mode direct
flussdiagramme Q445057 --waterway-link-mode host
flussdiagramme Q445057 --waterway-link-mode none
```

`host` erzeugt kein direktes SVG-`href`. Stattdessen tragen die interaktiven Gruppen `data-wikidata-id`, `data-svg-href`, `role="link"` und `tabindex="0"`, sodass eine umgebende Webseite Klick und Tastaturereignisse per Event-Delegation behandeln kann. `none` erzeugt weder Link noch interaktive Linkgruppe; die Objektgruppen behalten ihre Wikidata- und OSM-Datenattribute für eine rein maschinenlesbare Zuordnung.

`--embedded` blendet die sichtbare Überschrift aus, reduziert den oberen Leerraum und verwendet ohne ausdrückliche Linkoption automatisch `host`. Das semantische Wurzel-`<title>` bleibt erhalten. Der Standarddateiname lautet dann `Q445057-embedded.svg`.

```bash
flussdiagramme Q445057 --embedded
```

Beide Einstellungen sind absichtlich getrennt: Beispielsweise erzeugt `--embedded --waterway-link-mode none` ein eingebettetes SVG ohne Interaktion. Das SVG-Wurzelelement dokumentiert die Auswahl mit `data-embedded` und `data-waterway-link-mode`. Für die Kartenanwendung ist eine Inline-Einbindung in ein DIV vorgesehen; die Webseite verwendet die Wikidata-ID, um Kartengeometrie und nächstes SVG selbst zu laden.

### Konsolen-QA für OSM

`tidal_tag_at_inland_mouth` markiert `tidal=*` am Hauptlauf oder an seiner
Wasserweg-Relation, wenn der erkannte Empfänger ein Binnengewässer ohne
bekannten Gezeiteneinfluss ist. Der Hinweis betrifft auch `tidal=no` und
lädt zur Prüfung des konkreten OSM-Objekts ein.

Eine eindeutige gleichnamige Fortsetzung außerhalb der Wasserweg-Relation wird
in den Hauptlauf aufgenommen. `incomplete_waterway_relation` zeigt den fehlenden
Weg und die Relation an. Eine kurze Kette unbenannter Wege zwischen gleichnamigen
Abschnitten wird in Fließrichtung verbunden und als `unnamed_waterway_gap`
gemeldet. Die Gesamtlänge der unbenannten Verbindung darf höchstens 300 m
betragen. Bei mehreren passenden Verbindungen bleibt der Hauptlauf unverändert.

Unabhängig vom Debug-SVG prüft die Pipeline einige eindeutige Topologieauffälligkeiten und gibt sie ausschließlich als `QA-Hinweis [code]: …` auf der Konsole aus. Erkannt werden derzeit fehlende oder doppelte Way-Mitglieder der Hauptflussrelation, fehlende Nodes in Hauptlauf-Ways, mehrere unverbundene Komponenten der Hauptrelation, einzelne gegenüber dem insgesamt erkannten Hauptlauf umgekehrt gerichtete Ways sowie ein Neben-Way, der den Hauptlauf nur an einem inneren statt an einem Endnode berührt. Der letzte Fall macht die automatische Unterscheidung zwischen Zu- und Abfluss uneindeutig. `unsupported_main_waterway_type` meldet ein als Hauptlauf identifiziertes Way, dessen `waterway=*`-Wert nicht als hydrologische Linie unterstützt wird und den Hauptpfad deshalb vorzeitig abschneiden kann.

Zusätzlich meldet `named_waterway_without_wikidata` benannte, im Modell tatsächlich erkannte Gewässer ohne `wikidata=*` als mögliche Wikidata-Kandidaten. Bei Wasserweg-Relationen werden Relation und sämtliche geladenen Way-Mitglieder gemeinsam geprüft; eine ID auf einer dieser Ebenen genügt. Ist ein Relationsmitglied nicht geladen, wird vorsichtshalber kein Hinweis erzeugt. Fischpässe sind von dieser Kandidatenprüfung ausgenommen. Beispiel: `Schmidtstalbach` wird als `OSM-Relation 19145558` ausgegeben, solange weder die Relation noch eines ihrer Way-Mitglieder eine Wikidata-ID trägt.

Der regionale Build führt zusätzlich vor dem Rendering eine günstige Structural
QA über die bereits geladenen Waterway-Relations aus. Ihre strukturierten
Findings stehen im nativen Build-Bericht unter `structural_qa.findings` und
bleiben auch erhalten, wenn der Graphaufbau für das Gewässer scheitert. Erkannt
werden unter anderem Relations ohne Main Members, ausschließlich als
`side_stream` markierte Ways, unbekannte Member Roles sowie fehlende, doppelte
oder nicht unterstützte Main Members. Die Prüfung löst keine weitere Datenabfrage
aus und verändert die OSM-Daten nicht.

Relationsmitglieder mit der Rolle `tributary` werden als nicht unterstützt
gemeldet und bei der Prüfung auf fehlende oder doppelte Hauptlaufmitglieder
übergangen. Der vollständige Regionalbuild prüft zusätzlich geladene Ways
und Relationen mit `natural=water` auf ein fehlendes oder leeres `water=*`
(`missing_water_type`). Bei Auswahl einzelner Flüsse oder eines Kartenausschnitts
beschränkt sich die Prüfung auf die ausgewählten Kennungen.
Die [Admin-Konsole](docs/admin-console.md#qa-befunde) filtert Struktur- und
Modellbefunde auch bei erfolgreich veröffentlichten Gewässern.

Die Hinweise ändern weder OSM-Daten noch das hydrologische Ergebnis und erscheinen nicht im SVG. `--quiet` unterdrückt sie zusammen mit den übrigen Statusmeldungen. Eine vollständig in Gegenrichtung gemappte Relation kann allein aus ihrer eigenen Way-Reihenfolge nicht sicher erkannt werden, weil daraus zugleich die vermeintliche Mündung abgeleitet würde; zuverlässig erkennbar sind Richtungsbrüche einzelner Segmente innerhalb eines ansonsten konsistenten Hauptlaufs.

## SVG-Darstellung

Der Hauptlauf wird als senkrechte Linie dargestellt; die Mündung liegt bei `0 km`, die Flusskilometer steigen flussaufwärts. Die Überschrift steht standardmäßig mittig über Quelle und Hauptachse. Zusätzlich enthält jedes SVG ein Wurzel-`<title>` mit dem Gewässernamen, damit Browser und andere SVG-Betrachter einen sinnvollen Dokumenttitel verwenden können. Ein zusätzlicher sichtbarer Untertitel wird bewusst nicht ausgegeben.

### Vertikale Kilometerskalierung

Im Standardmodus `uniform` werden die unterschiedlichen sichtbaren Hauptlaufpositionen nach ihrem Flusskilometer sortiert und anschließend in gleich großen Schritten angeordnet. Die Kilometrierung bestimmt damit die Reihenfolge und Beschriftung, nicht aber den Abstand.

Nur im optionalen Modus `proportional` werden Punktereignisse und Anschlüsse linear nach ihrer Entfernung entlang des Hauptlaufgraphen positioniert. Dann gilt für die interne SVG-Koordinate:

```text
y(km) = oberer Rand + Diagrammhöhe × (1 - km / Hauptlauflänge)
```

Die Mündung liegt in beiden Modi am unteren Ende der Hauptachse und der obere Ursprung am oberen Ende. Im gleichmäßigen Modus wächst die Diagrammhöhe mit der Zahl unterschiedlicher sichtbarer Hauptlaufpunkte; im proportionalen Modus beträgt sie mindestens 900 SVG-Einheiten und wächst mit der Gesamtzahl der Ereignisse und Nebenäste. Horizontale Astlängen sind in beiden Fällen rein schematisch und besitzen keinen geografischen Maßstab.

### Fließrichtung

Die Fließrichtung wird nicht textuell an jedem Gewässerast angegeben, sondern durch ein durchgehendes zweifarbiges Chevronmuster über die volle Breite der Gewässerlinie. Eine zusätzliche Randlinie wird nicht gezeichnet.

Der Hauptlauf zeigt die Fließrichtung vom oberen Ursprung zur Mündung. Quellflüsse zeigen zum Entstehungspunkt, Zuflüsse zum Hauptlauf und Abflüsse vom Hauptlauf weg. Seitennetze zeigen die Richtung an jedem Hauptlaufport entsprechend dessen Rolle `outlet` oder `inlet`; das äußere Parallelstück folgt dem repräsentativen gerichteten Kernpfad. Ein lineares Mündungsgewässer erhält dasselbe Muster, soweit seine Fließrichtung aus den OSM-Daten bestimmt werden kann. Zusätzliche Pfeilspitzen an den Linienenden werden nicht verwendet.

Die Fließmarkierung ist von der eigentlichen Gewässerlinie getrennt und besitzt eigene CSS-Klassen. Für den Hauptlauf lautet sie insbesondere `.flow-indicator-main-stem`. Soll der Hauptlauf ohne Chevron-Muster dargestellt werden, genügt im CSS beispielsweise:

```css
.flow-indicator-main-stem {
    display: none;
}
```

Alle übrigen Fließmarkierungen lassen sich entsprechend über `.flow-indicator`, `.flow-indicator-tributary`, `.flow-indicator-distributary`, `.flow-indicator-side-stream` und `.flow-indicator-mouth-receiver` anpassen. Seitennetze besitzen zusätzlich `.flow-indicator-side-stream-outlet`, `.flow-indicator-side-stream-inlet` und `.flow-indicator-side-stream-spine`.

Die Richtungspalette wird in `src/flussdiagramme/styles/default.css` über CSS-Variablen festgelegt: Blau für den Hauptlauf, Grün für Zuflüsse und Quellgewässer sowie Ocker für Abflüsse und Mündungsgewässer. Fließgewässer und stehende Gewässer verwenden dieselbe Palette. Die vollständige Zuordnung beschreibt [Farben der Gewässerdiagramme](docs/diagram-colors.md).

Eigene Stylesheets können die Farben für Hell- und Dunkelmodus überschreiben:

```css
:root {
    --flow-main: #087ea0;
    --flow-inflow: #21875b;
    --flow-outflow: #b76814;
    --flow-chevron: #fff;
}

@media (prefers-color-scheme: dark) {
    :root {
        --flow-main: #52cbe7;
        --flow-inflow: #83dbab;
        --flow-outflow: #ffc26d;
        --flow-chevron: #12232e;
    }
}

.flow-chevron {
    fill: var(--flow-chevron);
    stroke: none;
}
```

Die Chevrons werden als SVG-`pattern` wiederholt. Ihre Form und ihr Wiederholungsabstand entstehen im Renderer; `stroke-dasharray` steuert das Chevronmuster nicht. Einzelheiten stehen unter [Wiederverwendete SVG-Grafiken](docs/svg-paint-reuse.md).

Die überlagerte zweite Farbe wird auf exakt dieselbe Linienbreite wie das jeweilige Gewässer begrenzt. Dadurch bleibt das Muster bei Hauptlauf, Zu- und Abflüssen sowie beim linearen Mündungsgewässer randlos.

Einfache Zu- und Abflüsse werden waagerecht auf der Seite des Hauptlaufs gezeichnet, auf der sie anhand der lokalen OSM-Geometrie tatsächlich liegen. Falls diese Seite nicht sicher bestimmt werden kann, wählt der Renderer weiterhin eine schematische Seite; die Fließrichtung bleibt trotzdem eindeutig, weil ein Zufluss zum Hauptlauf und ein Abfluss vom Hauptlauf weg fließt.

Die Labels enthalten weder „Zufluss“ noch „Abfluss“. Bei benannten Ästen erscheinen nur Name und Flusskilometer. Unbenannte Zuflüsse werden standardmäßig ausgeblendet und können mit `--show-unnamed-tributaries` zugeschaltet werden. Unbenannte Abflüsse erhalten keinen Ersatznamen aus `waterway=*`; der Roh-Typ wird nur im Debug-Modus angezeigt.

Zu- und Abfluss werden weiterhin bewusst aus der Richtung des OSM-Ways abgeleitet. Bei Gewässern soll die Node-Reihenfolge der Fließrichtung folgen:

- endet der Way am Hauptlauf, wird er als **Zufluss** interpretiert;
- beginnt der Way am Hauptlauf, wird er als **Abfluss** interpretiert;
- führt ein in OSM-Richtung durchgängiger Nicht-Hauptlauf-Pfad von einer Ausleitung zurück zu mindestens einer Wiedereinleitung, wird er als **Seitennetz** dargestellt.

Diese Auswertung ist absichtlich nicht „fehlertolerant“ im Sinne einer automatischen Plausibilitätskorrektur. Ist ein Gewässer in OSM entgegen seiner tatsächlichen Fließrichtung gemappt, soll sich dieser Datenfehler auch im erzeugten Fahrplan zeigen. Die Darstellung kann damit zugleich zur Qualitätskontrolle der OSM-Daten dienen.

Ein Anschluss mitten in einem einzelnen Way ist derzeit nicht eindeutig. In diesem Sonderfall bleibt vorerst eine einfache Heuristik anhand der Way-Aufteilung bestehen; solche Fälle sollten als Hinweis verstanden werden, die OSM-Topologie zu prüfen.

### Gerichtete Seitennetze

Seitennetze werden aus der in OSM vorgegebenen Way-Richtung abgeleitet. Eine Nicht-Hauptlauf-Kante vom Hauptlauf weg bildet einen `outlet`, eine zum Hauptlauf gerichtete Kante einen `inlet`. Nur wenn zwischen beiden ein vollständig gerichteter Pfad existiert, entsteht ein Seitennetz. Eine bloße ungerichtete Verbindung genügt nicht.

Damit wird beispielsweise die Sieber nicht mehr fälschlich als 40 km langer Seitenarm der Oder interpretiert: Zwar existiert über mehrere Gräben ein ungerichteter Graphpfad zu einem weit oberhalb liegenden Oder-Node, dessen Teilstücke besitzen aber entgegengesetzte Fließrichtungen. Die Sieber bleibt daher ein normaler Zufluss an ihrem einzigen gerichteten Oder-Anschluss.

Ein Seitennetz darf mehrere Ausleitungen und mehrere Wiedereinleitungen besitzen. Gerichtete Pfade, die gemeinsame Nodes verwenden, werden zu einem Netz gruppiert. Für jedes Anschluss-Node steht im River-JSON unter `connections` die Rolle `outlet` oder `inlet` sowie sein Flusskilometer. `way_ids`, `relation_id`, `path_node_ids` und `path_length_km` beschreiben weiterhin die verwendeten Kernpfade.

Die Benennung wird vom Ausleitungsweg her bestimmt: bevorzugt über eine passende Wasserweg-Relation, danach über `wikidata=*` beziehungsweise `name=*`. Ein anders benanntes Endstück darf den Kanal nicht umbenennen; so kann der Mühlengraben über ein kurzes Beber-Stück in die Oder zurückführen. Mehrteilige anonyme Routen ohne Relation, Wikidata-ID oder Namen am Auslass werden nicht als ein großes anonymes Seitennetz zusammengezogen. Ihre einzelnen Hauptlaufkontakte bleiben normale Zu-/Abflüsse.

Der Abruf erfolgt zweistufig. `connected_waterways.overpass` lädt die unmittelbare Umgebung, zwei begrenzte Way-Nachbarschaftsstufen und nur die Körper berührender Wasserweg-Relationen. Python bestimmt daraus die tatsächlich vom Hauptlauf weg gerichteten Ways. Nur für Relationen, die einen solchen Ausleitungs-Way enthalten, lädt `side_stream_relations.overpass` anschließend sämtliche Mitglieds-Ways und Nodes. Dadurch werden vollständige Kanäle erfasst, ohne zugleich alle Relationen zufällig erreichter Nebenflüsse vollständig herunterzuladen.

Seitennetze werden als zusammenhängender U-förmiger Pfad aus den beiden äußeren Hauptlaufports und dem parallelen Verlauf gezeichnet. `stroke-linecap: round` und `stroke-linejoin: round` erzeugen durchgängige abgerundete Ecken; weitere Ports stoßen als einzelne Querarme mit runder Kappe überlappungsfrei an den Parallelpfad. Ein Netz mit genau zwei weniger als 48 SVG-Einheiten auseinanderliegenden Anschlüssen verwendet die kürzere Ausladung des Presets, aber dieselbe robuste Pfadgeometrie. Alle Anschlusspositionen bleiben exakt auf ihren Flusskilometern. Die Klassen `.branch-side-stream-short`, `.branch-side-stream-long` und `.branch-side-network` erlauben getrennte CSS-Anpassungen.

Ein durchlaufendes Gewässer mit genau einem gemeinsamen Hauptlauf-Node wird als `waterway_contact` dargestellt, wenn seine unmittelbar benachbarten Nodes auf gegenüberliegenden Seiten des Hauptlaufs liegen. Die Linie setzt sich am Kontakt auf die andere Seite fort; Chevrons folgen der OSM-Way-Richtung. Der gemeinsame Node bleibt eine topologische Verbindung, keine behauptete höhenfreie Kreuzung. Endanschlüsse und echte Seitenarme behalten ihre Klassifikation.

Auch einteilige Seitenarme erhalten im River-JSON gerichtete `connections`, die aus dem ersten und letzten Hauptlaufkontakt in OSM-Way-Reihenfolge entstehen. Dadurch gilt das Chevron-Muster ebenso für die sehr kurzen, nicht relationsbasierten Fälle.

Zuflüsse, Ereignisse und erkannte innere Parallelpfade eines Seitennetzes werden am zugehörigen Seitenlauf dargestellt. Bei mehreren Routen pro Portpaar wird für den repräsentativen Kernpfad der kürzeste gerichtete Pfad verwendet. Gleichwertige Hauptarm-Aufspaltungen und Deltas bleiben zurückgestellt. Das optionale Metro-Layout verwendet kürzere diagonale Anschlüsse und berücksichtigt die gedrehten Labels; siehe [docs/metro-layout.md](docs/metro-layout.md).

### Wegpunkte und Ereignisse

Wehre, Furten und andere Punktereignisse werden als typisierte SVG-Symbole dargestellt. Die Art des Ereignisses steckt in CSS-Klassen wie `event-weir`, `event-ford`, `event-dam`, `event-mouth`, `event-source` oder `event-formation`. Die Flusskilometermarke wird immer angezeigt; ein Textlabel erscheint nur, wenn das OSM-Objekt einen Eigennamen besitzt.

Der hydrologische Graph nimmt nur tatsächliche Fließgewässer auf (`river`, `stream`, `canal`, `drain`, `ditch`, `tidal_channel`, `fish_pass`, `wadi`, `flowline`; beim identifizierten Hauptlauf zusätzlich `pressurised`). Andere Werte von `waterway=*` sind Merkmale am Verlauf und keine Nebenflüsse. Insbesondere werden geschlossene oder linienförmige Ways mit `waterway=dam`, `barrier=dam`, `waterway=weir` oder `barrier=weir` auf den Hauptlauf projiziert: Berührt ein solcher Way den Hauptpfad an mindestens einem Node, entsteht genau ein Ereignis. Bei mehreren Treffern liegt es zunächst in der Mitte ihres Kilometerintervalls. Gehört einer der Treffernodes zugleich zum unteren Rand eines durchflossenen Gewässers, hat diese stärkere topologische Zuordnung Vorrang und ein Damm wird exakt auf dessen Abschnittsgrenze gesetzt. Im River-JSON bleiben `object_type`, `osm_id`, `match_method`, `matched_node_ids`, `matched_km_range` und gegebenenfalls die Identität des begrenzten Gewässers für Debugging und OSM-QA erhalten.
Fahrrinnen (`waterway=fairway`) werden bei der Gewässererkennung übersprungen. Erkannte Meeresmündungen erhalten eine Fläche über die gesamte Diagrammbreite. Meere und Ozeane gehören nicht zum Katalog der Standgewässer.

### Durchflossene Abschnitte

Durchflossene Seen, Teiche, Stauseen und andere Wasserflächen werden nicht zu einem Punkt reduziert. Ein geschlossener Wasser-Way oder ein Wasser-Multipolygon wird als Abschnitt unter `passages` gespeichert, wenn der Hauptpfad mindestens zwei gemeinsame Rand-Nodes besitzt oder mindestens zwei seiner Nodes innerhalb der vollständig geladenen Wasserfläche liegen. Innere Ringe eines Multipolygons werden von der Flächenprüfung ausgenommen. Auch ein linienförmig gemappter Abschnitt mit `waterway=rapids` wird so behandelt. `water=river` und `waterway=riverbank` bleiben ausgeschlossen, damit das flächenhafte Bett des Hauptflusses nicht als durchflossenes Gewässer erscheint. Bei Multipolygonen ist die Relation die Identität; ihre Mitglieds-Ways werden nicht zusätzlich dargestellt.

Im SVG liegt jeder Abschnitt als abgerundete Fläche hinter dem Hauptlauf. Verschachtelte Abschnitte werden schmaler innerhalb des äußeren Abschnitts gezeichnet; der Hauptlauf mit seinem Chevron-Muster und punktförmige Ereignisse bleiben darüber sichtbar. Dämme ohne gemeinsamen Hauptlauf-Node können über gemeinsam gemappte Nodes mit dem Rand eines erkannten Gewässers verbunden werden. Ihre Lage wird anhand der näheren Passagegrenze bestimmt und dort als einzelnes Ereignis verankert. Die Feature-Abfrage verwendet `is_in`, um Wasserflächen zu laden, die Hauptlauf-Nodes enthalten, und lädt anschließend auch Damm- und Wehr-Ways an deren Grenzen. Beliebige geometrische Kreuzungen anderer Objektarten werden weiterhin nicht als hydrologische Verbindungen interpretiert.

Quelle und Mündung werden als eigene Endpunktsymbole dargestellt. Im Tooltip heißen sie schlicht „Quelle“ bzw. „Mündung“. An der Mündung versucht das Modell zusätzlich, das aufnehmende Gewässer zu bestimmen. Ein lineares aufnehmendes Gewässer wird waagerecht durch den Mündungspunkt gezeichnet und sein Name unterhalb der `0.0 km`-Marke angezeigt. Soweit sich aus der OSM-Way-Richtung eine Fließrichtung bestimmen lässt, wird sie durch dieselbe Chevron-Textur dargestellt; daraus ergibt sich zugleich, ob der dargestellte Fluss orografisch links oder rechts einmündet.

Bei einem See, Teich, Stausee, einer sonstigen Gewässerfläche oder dem Meer wird stattdessen eine richtungslose Gewässerfläche dargestellt. Die Anschluss-Abfrage berücksichtigt dafür auch `natural=water`, `water=*`, Wasser-Multipolygone und `natural=coastline`, soweit sie über die am Hauptlauf berührten OSM-Ways erreichbar sind.

Alle sichtbaren Beschriftungen werden in einer einzigen Textzeile ausgegeben. Der Renderer sammelt Ast-, Passage- und Ereignislabels vor dem Zeichnen in einem gemeinsamen abschließenden Layout-Durchlauf. Astlabels behalten die durch ihre Gewässerseite vorgegebene Seite. Labels durchflossener Gewässer sowie Wehre, Dämme und andere Punktereignisse dürfen anhand des lokalen Belegungsdrucks die weniger dicht belegte Seite wählen. Danach werden alle drei Labelarten auf jeder Seite gemeinsam nach ihrer gewünschten Kilometerposition sortiert und bei Bedarf auf mindestens 18 SVG-Einheiten Abstand verteilt. Das zugehörige Symbol, die Gewässerfläche beziehungsweise der Gewässeranschluss bleibt an der metrisch korrekten Position; bei einer Verschiebung verbindet eine Führungslinie (`.label-leader`) Label und Anker.

Die Kollisionsvermeidung misst derzeit keine tatsächlichen Textbreiten und verschiebt keine Ereignissymbole. Mehrere nahezu punktgleiche Symbole können sich deshalb weiterhin überdecken, während ihre Labels lesbar bleiben.

Die frühere pauschale Beschriftung „Verzweigung“ allein aufgrund eines Graphgrades > 2 wurde entfernt, weil daraus keine verlässliche hydrologische Bedeutung folgt.

### CSS und SVG-Struktur

Die SVG-Ausgabe ist so strukturiert, dass Darstellungselemente möglichst gezielt über CSS und stabile IDs angepasst werden können. Beispiele:

- `#main-stem`, `.river`, `.main-stem`
- `#flow-main-stem`, `.flow-indicator`, `.flow-indicator-main-stem`
- `#branch-way-<OSM-ID>`, `.branch-object`, `.branch-tributary`, `.branch-distributary`, `.branch-side-stream`, `.branch-side-stream-short`, `.branch-side-stream-long`, `.branch-side-network`
- `#flow-branch-way-<OSM-ID>`, `.flow-indicator-tributary`, `.flow-indicator-distributary`
- `#flow-side-stream-way-<OSM-ID>-port-<N>`, `#flow-side-stream-way-<OSM-ID>-spine`, `.flow-indicator-side-stream`
- `#source-formation`, `#source-branch-path-way-<OSM-ID>`, `.source-branch`, `.source-branch-label`, `.flow-indicator-source-branch`
- `#event-node-<OSM-ID>` beziehungsweise `#event-way-<OSM-ID>`, `.event-object`, `.event-object-weir`, `.event-object-ford`; die eigentlichen Symbole tragen zusätzlich `.event-weir`, `.event-ford`, `.event-mouth`, `.event-source` usw.
- `#passage-way-<OSM-ID>` beziehungsweise `#passage-relation-<OSM-ID>`, `.passage`, `.passage-shape`, `.passage-label`
- `#mouth-receiver-…`, `.mouth-receiver`, `.mouth-receiver-line`, `.receiver-area`, `.receiver-bank-left`, `.receiver-bank-right`
- `#flow-mouth-receiver`, `.flow-indicator-mouth-receiver`
- `#legend`, `.legend-text`, `.legend-title`
- `.debug`, `.debug-link`, `.debug-way-id`, `.debug-node-id`
- `.debug-trigger`, `.debug-card`, `.debug-card-panel`, `.debug-card-backdrop`, `.debug-card-close`
- `.label-leader`, `.event-label-leader`, `.branch-label-leader`

Die Trennung zwischen Objektgruppen und Symbolklassen ist bewusst: CSS-Eigenschaften wie `stroke` und `stroke-width` der Symbole dürfen nicht auf Textbeschriftungen vererbt werden.

Die sichtbaren Objekte liegen in vier expliziten SVG-Ebenen: `#passage-layer` enthält durchflossene Abschnitte, `#branch-layer` Mündungsgewässer, Zu-/Abflüsse und Seitennetze; darüber liegt `#main-stem-layer` mit Hauptlauf und dessen Chevron-Muster; `#event-layer` legt Quelle, Mündung, Wehre und andere Wegmarken zuletzt auf den Hauptlauf. Dadurch können Nebenlinien und Flächen das Hauptlaufmuster nicht überdecken.

Die Legende wird nur mit `--legend` gerendert. Sie verwendet für ihre Symbole dieselben Ereignis- und Gewässerklassen wie der eigentliche Verlauf und führt die tatsächlich vorkommenden Objektarten einzeln auf.

Das eingebettete CSS stammt standardmäßig aus `src/flussdiagramme/styles/default.css` oder aus der mit `--stylesheet` gewählten Datei. Änderungen an der Vorlage wirken auf anschließend erzeugte SVGs; bestehende SVG-Dateien bleiben vollständig eigenständig. Nur `--stylesheet-reference` erzeugt stattdessen eine externe CSS-Abhängigkeit.

## Architektur

```text
separate Overpass-Queries
        ↓
Download + optionaler Cache
        ↓
OSM-Rohdaten
        ↓
Graph / hydrologische Interpretation
        ↓
River-JSON
        ↓
Standalone-SVG
```

Die Overpass-Abfragen liegen separat unter `src/flussdiagramme/resources/queries/` und werden mit dem Python-Paket installiert. Der Cache enthält die Rohantworten und ist von den Queries getrennt. Die CSS-Quelle liegt separat im Repository und wird standardmäßig beim Erzeugen eingebettet. Die fertige SVG benötigt kein JavaScript und keine externen Daten; nur bei ausdrücklich gewähltem `--stylesheet-reference` hängt sie zusätzlich von der angegebenen CSS-Ressource ab.

## Wikidata-Abgleich und Gewässerkennungen

| Aufgabe | Befehl und Anleitung |
| --- | --- |
| Zuflüsse, Gewässeraussagen und freigegebene Neuanlagen als QuickStatements ausgeben | `flussdiagramme-wikidata-tributaries-export` · [Zufluss-Export](docs/wikidata-tributaries.md) |
| Fehlende LAWA-Kennzahlen mit amtlichem Beleg prüfen | `flussdiagramme-wikidata-gkz-export` · [LAWA-Export](docs/wikidata-gkz.md) |
| Gewässerkennungen und Quellenvergleich als CSV ausgeben | `flussdiagramme-waterbody-ids-export` · [Gewässerkennungen](docs/waterbody-identifiers.md) |

Der Zufluss-Export verwendet vorhandene Gewässermodelle und schreibt
QuickStatements und eine Prüfliste. Die Befehle lesen Wikidata und erzeugen
lokale Dateien. Wikidata-Änderungen werden anschließend in QuickStatements
ausgeführt. Für vorhandene Aufrufe und ausführliche JSON-Importvorschläge steht
`flussdiagramme-wikidata-import` weiterhin zur Verfügung.

## Tests

```bash
pytest
```

Die Tests arbeiten mit lokalen Fixtures und benötigen kein Netzwerk.

## Aktuelle Grenzen

Die Bestimmung von Mündung und Hauptlauf ist derzeit heuristisch. Mehrteilige gerichtete Seitennetze mit mehreren Hauptlaufanschlüssen werden unterstützt, soweit ihre Ausleitungsrelationen vollständig oder ihre Ways innerhalb der begrenzten Nachbarschaftsabfrage vorliegen. Wasserflächen können bereits über enthaltene Hauptlauf-Nodes und Dämme über ihre Zugehörigkeit zu einem erkannten Gewässerrand zugeordnet werden. Komplexe Deltas, gleichwertige Hauptarme, innere Verzweigungen und Ereignisse der Seitennetze, hierarchische Nebengewässersysteme sowie die allgemeine räumliche Projektion anderer Merkmale ohne gemeinsamen OSM-Node sind weitere Ausbauschritte.

Für später ist außerdem Internationalisierung vorgesehen: Zahlenformat und Dezimaltrennzeichen sollen über eine Locale gesteuert werden können, und bei mehrsprachigen OSM-Namen soll eine gewünschte Sprachvariante (`name:de`, `name:en` usw.) auswählbar sein. Das ist derzeit noch nicht implementiert.

## Dokumentation und Wartung

Alle CLI-Programme erläutern ihre Optionen mit `--help`; separate Manpages werden nicht mehr erzeugt oder installiert. [REGIONAL.md](REGIONAL.md) beschreibt die Einrichtung und den inkrementellen PBF-Build, [WEB.md](WEB.md) die Veröffentlichung. Weitere Themen: [Katalogkacheln](docs/catalogue-tiles.md), [Build-Größe](docs/build-size.md), [Benachrichtigungen](docs/notifications.md), [Metro-Layout](docs/metro-layout.md), [Projektprüfung vom 11. Oktober 2026](docs/project-review-2026-10-11.md), [Rust-Kern-Roadmap](docs/rust-core-roadmap.md), [Einzugsgebiete](docs/catchments.md) und [Gewässerkennungen](docs/waterbody-identifiers.md).

### Ein Build in Rust

Die ursprünglichen Referenzimplementierungen sind entfernt. Die Python-CLI
beschafft bei Einzelgewässern OSM-Daten und übergibt sie an den nativen Worker.
Der regionale Build verarbeitet die PBFs direkt in Rust. Gespeichertes River-JSON
wird ebenfalls durch den Rust-Renderer ausgegeben.

Tests verwenden feste Topologie-Erwartungen und fachliche Assertions gegen die
nativen Ergebnisse. Es gibt keinen zweiten produktiven Build für Vergleichsläufe.
Historische Migrationsberichte beschreiben frühere Zustände.
