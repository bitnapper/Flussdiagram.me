import argparse
import json
from pathlib import Path
import re

import pytest

from riverfahrplan.catalogue import (
    CATALOGUE_SCHEMA_VERSION,
    build_catalogue,
    filter_catalogue,
    parse_region_bbox,
)
from riverfahrplan.graph import build_graph
from riverfahrplan.geojson import GEOJSON_SCHEMA_VERSION, river_geojson
from riverfahrplan.hydrology import build_river_model
from riverfahrplan.manifest import MANIFEST_SCHEMA_VERSION, manifest_entry, write_manifest
from riverfahrplan.pipeline import load_dataset_file, process
from riverfahrplan.relation_members import relation_way_ids
from riverfahrplan.resources import default_web_dir
from riverfahrplan.svg_renderer import render_svg
from riverfahrplan.web_assets import copy_web_assets, prepare_web_site

FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"
WEB_DIR = default_web_dir()


def _complete_manifest_case(tmp_path):
    case_dir = tmp_path / "testfluss"
    dataset = load_dataset_file(FIXTURE)
    model = process(
        "QTEST",
        dataset,
        case_dir / "river.json",
        case_dir / "QTEST.svg",
        geojson_path=case_dir / "QTEST.geojson",
        embedded=True, waterway_link_mode="host",
    )
    return case_dir, case_dir / "QTEST.geojson"


def _rewrite_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def test_static_web_app_uses_local_oss_assets_and_generated_indexes():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    imprint = (WEB_DIR / "impressum.html").read_text(encoding="utf-8")
    privacy = (WEB_DIR / "datenschutz.html").read_text(encoding="utf-8")
    app = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    metadata = (WEB_DIR / "metadata.js").read_text(encoding="utf-8")
    osm_editor = (WEB_DIR / "osm-editor.js").read_text(encoding="utf-8")
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    config = (WEB_DIR / "config.js").read_text(encoding="utf-8")

    assert 'href="vendor/leaflet.css"' in html
    assert 'src="vendor/leaflet.js"' in html
    assert 'src="metadata.js"' in html
    assert html.index('src="metadata.js"') < html.index('src="app.js"')
    assert 'href="app.css"' in html
    assert 'href="app.css"' in imprint
    assert 'href="app.css"' in privacy
    assert "app.css?v=" not in imprint
    assert "app.css?v=" not in privacy
    assert 'src="app.js"' in html
    assert 'src="river-ids.js"' in html
    assert html.index('src="river-ids.js"') < html.index('src="app.js"')
    assert 'fetch(url, { cache: "no-cache", ...options })' in app
    assert 'riverIds.wikidataHash(qid, window.location.hash)' in app
    assert 'riverIds.resolveHash(window.location.hash, state.manifest.rivers)' in app
    assert 'src="osm-map-link.js"' in html
    assert html.index('src="osm-map-link.js"') < html.index('src="app.js"')
    assert 'id="osm-map-link"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert 'map.on("moveend zoomend"' in app
    assert 'updateOsmMapLink();' in app
    assert 'window.location.pathname.endsWith("/index.html")' in app
    assert 'history.replaceState(history.state, "", url)' in app
    assert 'href="./"' in imprint
    assert 'href="./"' in privacy
    assert "cdn" not in html.lower()
    assert "fonts.googleapis.com" not in html.lower()
    assert "fonts.gstatic.com" not in html.lower()
    assert '<link rel="canonical" href="https://flussdiagram.me/">' in html
    assert "<title>Flussdiagram.me – World Wide Waterways</title>" in html
    assert 'href="https://flussdiagram.me/"' in html
    assert 'href="https://www.openstreetmap.org/">OSM</a>' in html
    assert 'href="https://www.wikidata.org/">Wikidata</a>' in html
    assert "World Wide Waterways:" in html
    assert 'href="impressum.html"' in html
    assert 'href="datenschutz.html"' in html
    assert '<script' not in imprint.lower()
    assert '<script' not in privacy.lower()
    assert "@bitnapper:datenburg.org" in imprint
    assert "@bitnapper:datenburg.org" in privacy
    assert "privates, nicht-kommerzielles Projekt" in imprint
    assert "https://tile.openstreetmap.org/" in privacy
    assert "https://www.wikidata.org/w/api.php" in privacy
    assert "https://commons.wikimedia.org/" in privacy
    assert "https://upload.wikimedia.org/" in privacy
    assert "IP-Adresse" in privacy
    assert "kein externer Font-Dienst" in privacy
    assert 'aria-current="page"' in imprint
    assert 'aria-current="page"' in privacy
    assert "Flussfahrplan" not in html
    assert "manifest.json" in config
    assert "web-index.json" in config
    assert "catalogueMinZoom: 13" in config
    assert "https://www.wikidata.org/w/api.php" in config
    assert "catalogueMinZoom: 13" in app
    assert "zoomSnap: 0.25" in config
    assert "zoomSnap: config.zoomSnap" in app
    assert "L.geoJSON" in app
    assert "map.fitBounds" in app
    assert "const bounds = catalogueBounds(index.bbox)" in app
    assert "map.setMaxBounds(bounds)" in app
    assert "maxBoundsViscosity: 1.0" in app
    assert "maxZoom: identity ? 18 : 22" in app
    assert "map.invalidateSize" in app
    assert "featureIntersectsBounds(feature, viewport)" in app
    assert "riverGeometryByQid: new Map()" in app
    assert "prefetchVisibleRiverGeometry" not in app
    assert "loadRiverGeometry(entry)" in app
    assert "state.riverGeometryByQid.delete(qid)" in app
    assert 'feature.properties?.feature_type === "main_stem"' in app
    assert "diagramHighlightLayer" in app
    assert "indexDiagramFeatures(geometry)" in app
    assert 'elements.diagram.addEventListener("pointerover"' in app
    assert 'elements.diagram.addEventListener("focusin"' in app
    assert "pointToLayer" in app
    assert "data-wikidata-id" in app
    assert "DOMParser" in app
    assert 'svg.style.setProperty("--diagram-native-width"' in app
    assert 'id="river-qid"' not in html
    assert 'class="close-button"' in html
    assert 'aria-label="Diagramm schließen"' in html
    assert 'id="debug-button"' in html
    assert 'aria-pressed="false"' in html
    assert 'id="debug-section"' in html
    assert html.index('id="object-section"') < html.index('id="debug-section"')
    assert "#river-view > .debug-section" not in css
    assert ".debug-section {" not in css
    assert 'id="debug-findings"' in html
    assert 'id="debug-name-comparison"' in html
    assert 'elements.debugNameComparison.replaceChildren(' in app
    assert "https://www.wikidata.org/wiki/" in app
    assert "wikidataLink(river.wikidata_id)" in app
    assert "river.metadata?.osm_objects" in app
    assert 'addMetadataRow(elements.riverMetadata, "Namen in OSM"' not in app
    assert "osmRiverNameObjects(river)" in app
    assert "metadataApi.differingNames(osmEntries, wikidataEntries)" in app
    assert '"Abweichende Namen (OSM)"' in app
    assert '"Abweichende Namen (Wikidata)"' in app
    assert 'id="river-name-summary"' in html
    assert '"Quelle", sourceDescription(river)' in app
    assert "Zusammenfluss von" in app
    assert '"Feuchtgebiet"' in app
    assert "osmRecordsForObject(river, record)" in app
    assert "river.metadata?.qa_findings" in app
    assert "branch.qa_flags" in app
    assert "renderQaLayer(findings)" in app
    assert "state.debugMode" in app
    assert "setDebugMode(!state.debugMode)" in app
    assert "https://www.openstreetmap.org/edit?" in osm_editor
    assert "RIVERFAHRPLAN_OSM_EDITOR" in app
    assert "state.expertMode" in app
    assert "expertNameEditLinks(records)" in app
    assert "osmEditor.josmRemoteUrl(record)" in app
    assert 'aria-label", "Bearbeitungslinks für abweichende OSM-Namen"' in app
    assert 'src="osm-editor.js"' in html
    assert ".expert-edit-link" in css
    assert "osmObjectReference(osmRecord, state.debugMode)" in app
    assert ".debug-finding" in css
    assert ".debug-button[aria-pressed=\"true\"]" in css
    assert ".metadata-values" in css
    assert "wikidataClient.load(river.wikidata_id)" in app
    assert 'link.referrerPolicy = "no-referrer"' in app
    assert 'credentials: "omit"' in metadata
    assert 'referrerPolicy: "no-referrer"' in metadata
    assert "compareNames" in metadata
    assert "compareLength" in metadata
    assert "compareEntityIds" in metadata
    assert "preferredLanguages" in metadata
    assert 'quantityClaims(entity, "P2043")' in metadata
    assert 'itemFacts(entity, "P885")' in metadata
    assert 'itemFacts(entity, "P403")' in metadata
    assert 'imageClaims(entity, languages)' in metadata
    assert 'stringClaims(entity, "P3866")' in metadata
    assert 'itemFacts(entity, "P974")' in metadata
    assert 'itemFacts(entity, "P469")' in metadata
    assert '"P3871"' in metadata
    assert 'Q27834806: "left"' in metadata
    assert 'Q25303601: "right"' in metadata
    assert "compareTributarySide" in metadata
    assert '"Orografische Zuflussseite"' in app
    assert "river.mouth_receiver?.bank" in app
    assert "Links und rechts beziehen sich auf die Fließrichtung des Mündungsgewässers" in app
    assert 'term.title = explanation' in app
    assert 'term.tabIndex = 0' in app
    assert '.fact-term:focus-visible' in css
    assert '"P2046"' in metadata
    assert '"P2234"' in metadata
    assert '"squareMetres"' in metadata
    assert '"cubicMetres"' in metadata
    assert '"Wasserfläche"' in app
    assert '"Volumen"' in app
    assert '"Fläche (Wikidata)"' not in app
    assert '"Volumen (Wikidata)"' not in app
    assert "renderWikidataMeasurements(data.facts, river)" in app
    assert ".wikidata-measurements" in css
    assert "compareCounts" in metadata
    assert "renderFactComparison(river, data.facts)" in app
    assert "loadWikidataImage(river, data.facts, requestId)" in app
    assert "renderWikidataImage(river, imageData)" in app
    assert "createCommonsClient" in metadata
    assert "commonsClient.loadMany(candidates)" in app
    assert "metadataApi.choosePreferredImage(images)" in app
    assert "projectIcon(project)" in app
    assert 'document.createElementNS("http://www.w3.org/2000/svg"' in app
    assert '"metadata-link-language"' in app
    assert ".metadata-project-icon" in css
    assert ".metadata-link-language" in css
    assert 'id="river-image"' in html
    assert 'id="river-identifiers"' in html
    assert "elements.riverImage.replaceChildren" in app
    assert '"Wikidata-ID"' in app
    assert '"OSM-Relation"' in app
    assert ".river-identifiers" in css
    assert 'image.referrerPolicy = "no-referrer"' in app
    assert 'image.loading = "lazy"' in app
    assert "LAWA-Gewässerkennzahl" in app
    assert 'caption.textContent = "Faktenabgleich"' in app
    assert '"Länge"' in app
    assert '["Quelle", modelSourceFacts(river)' in app
    assert '["Mündung", modelMouthFacts(river)' in app
    assert "--side-panel-max-width: 52rem" in css
    assert "clamp(var(--side-panel-min-width), 50%, var(--side-panel-max-width))" in css
    assert "--diagram-fallback-width: 800px" in css
    assert "max-width: var(--diagram-native-width, var(--diagram-fallback-width))" in css
    assert "width: 100%" in css
    assert "overflow-x: hidden" in css
    assert ".name-comparison .comparison-result" in css
    assert 'badge.setAttribute("aria-label", label)' in app
    assert "badge.title = label" in app
    assert ".diagram svg .event-label" in css
    assert "font-size: 16px" in css
    assert "@media (prefers-color-scheme: dark)" in css
    assert "color-scheme: light dark" in css
    assert ".diagram svg .background" in css
    assert ".diagram svg text" in css
    assert "fill: var(--diagram-ink)" in css
    assert "--diagram-symbol-fill" in css
    assert "linear-gradient(#fff, #f7fbfc)" not in css
    assert 'font-family: "B612"' in css
    assert 'url("fonts/B612-Regular.ttf")' in css
    assert 'url("fonts/B612-Bold.ttf")' in css
    assert css.count("font-display: swap") == 5
    assert 'font-family: "Libertinus Serif", Georgia, serif;' in css
    assert "fonts.googleapis.com" not in css.lower()
    assert "fonts.gstatic.com" not in css.lower()
    assert ".site-tagline" in css
    assert ".legal-content" in css
    assert ".legal-nav" in css
    assert ".eyebrow a:hover" in css
    assert "river-selected" not in app
    assert (WEB_DIR / "vendor" / "leaflet.js").is_file()
    assert (WEB_DIR / "vendor" / "leaflet.css").is_file()
    licence = (WEB_DIR / "vendor" / "LEAFLET-LICENSE").read_text(
        encoding="utf-8"
    )
    assert "BSD 2-Clause License" in licence


def test_web_asset_copy_adds_content_versions(tmp_path):
    versions = copy_web_assets(WEB_DIR, tmp_path)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    css = (tmp_path / "app.css").read_text(encoding="utf-8")
    imprint = (tmp_path / "impressum.html").read_text(encoding="utf-8")
    privacy = (tmp_path / "datenschutz.html").read_text(encoding="utf-8")

    for asset in (
        "favicon.svg",
        "vendor/leaflet.css",
        "app.css",
        "vendor/leaflet.js",
        "metadata.js",
        "osm-map-link.js",
        "osm-editor.js",
        "river-ids.js",
        "app.js",
    ):
        assert f'{asset}?v={versions[asset]}' in html
        assert re.fullmatch(r"[0-9a-f]{12}", versions[asset])

    for font in (
        "fonts/B612-Regular.ttf",
        "fonts/B612-Bold.ttf",
        "fonts/LibertinusSerif-Regular.otf",
        "fonts/LibertinusSerif-Semibold.otf",
        "fonts/LibertinusSerif-Bold.otf",
    ):
        assert f'{font}?v={versions[font]}' in css
        assert re.fullmatch(r"[0-9a-f]{12}", versions[font])

    assert 'src="config.js"' in html
    assert 'src="config.js?v=' not in html
    assert f'app.css?v={versions["app.css"]}' in imprint
    assert f'app.css?v={versions["app.css"]}' in privacy
    assert "app.css?v=110" not in imprint
    assert "app.css?v=110" not in privacy
    assert (tmp_path / "vendor" / "leaflet.js").read_bytes() == (
        WEB_DIR / "vendor" / "leaflet.js"
    ).read_bytes()


def test_darkmode_chevrons_use_a_dedicated_high_contrast_colour():
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    svg_css = (Path(__file__).parents[1] / "src" / "riverfahrplan" / "styles" / "default.css").read_text(encoding="utf-8")
    for stylesheet in (css, svg_css):
        assert "--flow-main:#087ea0" in stylesheet
        assert "--flow-chevron:#fff" in stylesheet
        assert "--flow-main:#52cbe7" in stylesheet
        assert "--flow-chevron:#12232e" in stylesheet
        assert "prefers-color-scheme:dark" in stylesheet
        assert "fill:var(--flow-chevron)" in stylesheet


def test_darkmode_underground_outline_uses_a_high_contrast_colour():
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    svg_css = (
        Path(__file__).parents[1]
        / "src" / "riverfahrplan" / "styles" / "default.css"
    ).read_text(encoding="utf-8")
    assert "--diagram-underground-outline: #273744" in css
    assert "--diagram-underground-outline: #d9e5ea" in css
    assert "--underground-outline: var(--diagram-underground-outline)" in css
    assert "stroke: var(--diagram-underground-outline)" in css
    assert "stroke:var(--underground-outline,#273744)" in svg_css


def test_geojson_maps_multiway_side_stream_to_all_osm_identities():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    data = river_geojson(model, dataset)
    feature = next(
        feature
        for feature in data["features"]
        if feature["id"] == "diagram-branch-way-201"
    )

    assert feature["properties"]["diagram_object_type"] == "branch"
    assert feature["properties"]["kind"] == "side_stream"
    assert feature["properties"]["osm_way_ids"] == [201, 202, 203]
    assert feature["properties"]["osm_relation_ids"] == [901]
    assert feature["geometry"]["type"] == "MultiLineString"
    assert len(feature["geometry"]["coordinates"]) == 3


def test_geojson_maps_nested_relation_geometry_in_member_order():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    relation_type = type(dataset.relations[901])
    dataset.relations[902] = relation_type(
        902,
        {"type": "waterway", "waterway": "canal"},
        [
            {"type": "way", "ref": 202, "role": ""},
            {"type": "way", "ref": 203, "role": ""},
        ],
    )
    dataset.relations[901].members = [
        {"type": "way", "ref": 201, "role": ""},
        {"type": "relation", "ref": 902, "role": ""},
    ]

    data = river_geojson(model, dataset)
    feature = next(
        feature
        for feature in data["features"]
        if feature["id"] == "diagram-branch-way-201"
    )

    assert feature["geometry"]["type"] == "MultiLineString"
    assert feature["geometry"]["coordinates"] == [
        [[10.0, 50.003], [9.99, 50.003]],
        [[9.99, 50.003], [9.99, 50.001]],
        [[9.99, 50.001], [10.0, 50.001]],
    ]


def test_relation_way_ids_handles_cycles_and_missing_relations():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    relation_type = type(dataset.relations[901])
    dataset.relations[902] = relation_type(
        902,
        {},
        [
            {"type": "way", "ref": 202, "role": ""},
            {"type": "relation", "ref": 901, "role": ""},
            {"type": "relation", "ref": 999, "role": ""},
        ],
    )
    dataset.relations[901].members = [
        {"type": "way", "ref": 201, "role": ""},
        {"type": "relation", "ref": 902, "role": ""},
        {"type": "way", "ref": 201, "role": ""},
    ]

    way_ids, missing_relation_ids = relation_way_ids(
        dataset, dataset.relations[901]
    )

    assert way_ids == [201, 202]
    assert missing_relation_ids == {999}


def test_geojson_uses_main_path_in_flow_direction():
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    data = river_geojson(model, dataset)
    feature = data["features"][0]

    assert data["type"] == "FeatureCollection"
    assert data["schema_version"] == GEOJSON_SCHEMA_VERSION
    assert data["bbox"] == [10.0, 50.0, 10.0, 50.02]
    assert feature["id"] == "river-QTEST"
    assert feature["properties"]["wikidata_id"] == "QTEST"
    assert feature["properties"]["osm_relation_ids"] == [900]
    assert feature["properties"]["coordinate_order"] == "source_to_mouth"
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[10.0, 50.02], [10.0, 50.01], [10.0, 50.0]],
    }

    diagram_features = {feature["id"]: feature for feature in data["features"][1:]}
    assert set(diagram_features) == {
        "diagram-event-node-1",
        "diagram-event-node-2",
        "diagram-event-node-3",
        "diagram-branch-way-200",
        "diagram-mouth-receiver-way-300",
    }
    weir = diagram_features["diagram-event-node-2"]
    assert weir["properties"] == {
        "feature_type": "diagram_object",
        "diagram_object_type": "event",
        "kind": "weir",
        "label": "Testwehr",
        "osm_node_ids": [2],
        "osm_way_ids": [],
        "osm_relation_ids": [],
    }
    assert weir["geometry"] == {
        "type": "Point",
        "coordinates": [10.0, 50.01],
    }
    tributary = diagram_features["diagram-branch-way-200"]
    assert tributary["properties"]["osm_way_ids"] == [200]
    assert tributary["geometry"] == {
        "type": "LineString",
        "coordinates": [[9.99, 50.015], [10.0, 50.01]],
    }
    receiver = diagram_features["diagram-mouth-receiver-way-300"]
    assert receiver["properties"]["osm_way_ids"] == [300]
    assert receiver["geometry"] == {
        "type": "LineString",
        "coordinates": [[10.0, 50.0], [10.01, 50.005]],
    }


def test_process_can_write_geojson_without_another_data_request(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    geojson_output = tmp_path / "geometry" / "QTEST.geojson"

    process(
        "QTEST",
        dataset,
        tmp_path / "river.json",
        tmp_path / "river.svg",
        geojson_path=geojson_output,
    )

    data = json.loads(geojson_output.read_text(encoding="utf-8"))
    assert data["features"][0]["properties"]["name"] == "Testfluss"


def test_manifest_connects_validated_web_artifacts(tmp_path):
    case_dir = tmp_path / "testfluss"
    dataset = load_dataset_file(FIXTURE)
    model = process(
        "QTEST",
        dataset,
        case_dir / "river.json",
        case_dir / "QTEST.svg",
        geojson_path=case_dir / "QTEST.geojson",
        embedded=True, waterway_link_mode="host",
    )

    manifest_path, manifest = write_manifest(
        [case_dir], tmp_path / "manifest.json"
    )
    written = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert written == manifest
    assert written["schema_version"] == MANIFEST_SCHEMA_VERSION
    assert written["generator"]["name"] == "osm-river-fahrplan"
    assert written["rivers"] == [
        {
            "wikidata_id": "QTEST",
            "name": "Testfluss",
            "length_km": model.main_length_km,
            "source_kind": "point",
            "bbox": [10.0, 50.0, 10.0, 50.02],
            "osm_way_ids": [100],
            "osm_relation_ids": [900],
            "lawa_ids": [],
            "geojson_schema_version": GEOJSON_SCHEMA_VERSION,
            "artifacts": {
                "svg": "testfluss/QTEST.svg",
                "river_json": "testfluss/river.json",
                "geojson": "testfluss/QTEST.geojson",
            },
        }
    ]


def test_manifest_indexes_main_osm_lawa_ids_only(tmp_path):
    case_dir, _ = _complete_manifest_case(tmp_path)
    model_path = case_dir / "river.json"
    model = json.loads(model_path.read_text(encoding="utf-8"))
    records = model["metadata"]["osm_objects"]
    next(record for record in records if record["object_type"] == "way" and
         record["osm_id"] == 100)["tags"]["ref:fgkz"] = "0042; 0171"
    next(record for record in records if record["object_type"] == "relation" and
         record["osm_id"] == 900)["tags"]["ref:fgkz"] = "0042"
    next(record for record in records if record["object_type"] == "way" and
         record["osm_id"] == 200)["tags"]["ref:fgkz"] = "9999"
    model_path.write_text(json.dumps(model), encoding="utf-8")

    entry = manifest_entry(case_dir, tmp_path)
    assert entry["osm_way_ids"] == [100]
    assert entry["osm_relation_ids"] == [900]
    assert entry["lawa_ids"] == ["0042", "0171"]


def test_manifest_rejects_mismatched_wikidata_id(tmp_path):
    case_dir = tmp_path / "testfluss"
    dataset = load_dataset_file(FIXTURE)
    model = process(
        "QTEST",
        dataset,
        case_dir / "river.json",
        case_dir / "QTEST.svg",
        geojson_path=case_dir / "QTEST.geojson",
        embedded=True, waterway_link_mode="host",
    )
    geojson = json.loads((case_dir / "QTEST.geojson").read_text(encoding="utf-8"))
    geojson["features"][0]["properties"]["wikidata_id"] = "QOTHER"
    (case_dir / "QTEST.geojson").write_text(
        json.dumps(geojson), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="QID stimmt"):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_manifest_rejects_unsupported_geojson_schema_version(tmp_path):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    geojson["schema_version"] = 3
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match="Schemaversion"):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_manifest_requires_main_stem_as_first_geojson_feature(tmp_path):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    geojson["features"][0]["properties"]["feature_type"] = "diagram_object"
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match="feature_type=main_stem"):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_manifest_requires_diagram_object_type(tmp_path):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    del geojson["features"][1]["properties"]["diagram_object_type"]
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match="diagram_object_type"):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_manifest_requires_all_diagram_identity_arrays(tmp_path):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    del geojson["features"][1]["properties"]["osm_way_ids"]
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match="osm_way_ids als Liste"):
        write_manifest([case_dir], tmp_path / "manifest.json")


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ("2", "als Liste"),
        ([0], "ungültige OSM-IDs"),
        ([-1], "ungültige OSM-IDs"),
        ([True], "ungültige OSM-IDs"),
        (["2"], "ungültige OSM-IDs"),
        ([2, 2], "doppelte OSM-IDs"),
    ],
)
def test_manifest_rejects_malformed_diagram_identity_arrays(
    tmp_path, values, message
):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    geojson["features"][1]["properties"]["osm_node_ids"] = values
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match=message):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_manifest_requires_diagram_object_identity(tmp_path):
    case_dir, geojson_path = _complete_manifest_case(tmp_path)
    geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
    properties = geojson["features"][1]["properties"]
    for key in ("osm_node_ids", "osm_way_ids", "osm_relation_ids"):
        properties[key] = []
    _rewrite_json(geojson_path, geojson)

    with pytest.raises(ValueError, match="keine OSM-Identität"):
        write_manifest([case_dir], tmp_path / "manifest.json")


def test_catalogue_groups_qid_waterways_and_marks_diagram_availability():
    dataset = load_dataset_file(FIXTURE)
    # A QID on a member way must not create a duplicate feature beside its
    # parent waterway relation.
    dataset.ways[100].tags["wikidata"] = "QTEST"
    relation_type = type(dataset.relations[900])
    dataset.relations[901] = relation_type(
        901,
        {"type": "waterway", "waterway": "stream", "name": "Testbach"},
        [{"type": "way", "ref": 200, "role": "main_stream"}],
    )
    dataset.relations[900].members.append(
        {"type": "relation", "ref": 901, "role": "tributary"}
    )

    catalogue = build_catalogue(dataset, {"QTEST"})

    assert catalogue["schema_version"] == CATALOGUE_SCHEMA_VERSION
    assert catalogue["bbox"] == [9.99, 50.0, 10.01, 50.02]
    assert len(catalogue["features"]) == 3
    feature = next(item for item in catalogue["features"] if item["properties"]["wikidata_id"] == "QTEST")
    assert feature["id"] == "waterway-QTEST"
    assert feature["bbox"] == [10.0, 50.0, 10.0, 50.02]
    assert feature["properties"] == {
        "feature_type": "waterway",
        "wikidata_id": "QTEST",
        "name": "Testfluss",
        "waterway_types": ["river"],
        "osm_relation_ids": [900],
        "osm_way_ids": [100],
        "geometry_complete": True,
        "diagram_available": True,
    }
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[10.0, 50.02], [10.0, 50.01], [10.0, 50.0]],
    }
    osm_only = next(item for item in catalogue["features"] if item["properties"].get("river_id") == "R901")
    assert osm_only["properties"]["wikidata_id"] is None
    assert osm_only["properties"]["osm_relation_ids"] == [901]
    assert osm_only["properties"]["diagram_available"] is False
    way_only = next(item for item in catalogue["features"] if item["properties"].get("river_id") == "W300")
    assert way_only["properties"]["osm_way_ids"] == [300]


def test_catalogue_keeps_partial_qid_waterway_visible():
    dataset = load_dataset_file(FIXTURE)
    del dataset.nodes[2]

    catalogue = build_catalogue(dataset, set())

    feature = catalogue["features"][0]
    assert feature["properties"]["geometry_complete"] is False
    assert feature["properties"]["diagram_available"] is False
    assert feature["geometry"] is None


def test_osm_only_relation_has_own_renderable_diagram(tmp_path):
    from riverfahrplan.regional import RegionalDatasetIndex
    from riverfahrplan.diagnose import diagnose
    from riverfahrplan.osm import OsmDataset

    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    relation = next(item for item in data["elements"] if item["type"] == "relation")
    relation["tags"].pop("wikidata")
    dataset = OsmDataset()
    dataset.merge_json(data)
    catalogue = build_catalogue(dataset, {"R900"})
    feature = catalogue["features"][0]
    assert feature["properties"]["river_id"] == "R900"
    assert feature["properties"]["wikidata_id"] is None
    assert feature["properties"]["diagram_available"] is True

    case_dir = tmp_path / "R900"
    model = process("R900", RegionalDatasetIndex(dataset).subset_for("R900"),
                    case_dir / "river.json", case_dir / "R900.svg",
                    geojson_path=case_dir / "R900.geojson", embedded=True,
                    waterway_link_mode="host")
    entry = manifest_entry(case_dir, tmp_path)
    assert entry["river_id"] == "R900"
    assert entry["wikidata_id"] is None
    report = {"rivers": [{"wikidata_id": "R900", "status": "ok"}]}
    result = diagnose(report, catalogue, {"rivers": [entry]},
                      osm_relation_id=900)
    assert result["status"] == "rendered"


def test_way_only_components_group_connected_names_without_merging_distant_ways():
    from riverfahrplan.osm import OsmNode, OsmWay

    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[6] = OsmNode(6, 9.98, 50.015)
    dataset.nodes[7] = OsmNode(7, 9.97, 50.015)
    dataset.nodes[8] = OsmNode(8, 9.97, 50.017)
    dataset.ways[201] = OsmWay(201, [6, 4], {"name": "Testbach", "waterway": "stream"})
    dataset.ways[202] = OsmWay(202, [7, 8], {"name": "Testbach", "waterway": "stream"})
    dataset.ways[10] = OsmWay(10, [4, 2], {
        "name": "Testbach", "waterway": "fish_pass",
    })
    catalogue = build_catalogue(dataset)
    by_id = {feature["properties"].get("river_id"): feature
             for feature in catalogue["features"]}
    assert by_id["W200"]["properties"]["osm_way_ids"] == [200, 201]
    assert by_id["W202"]["properties"]["osm_way_ids"] == [202]
    assert by_id["W200"]["properties"]["wikidata_id"] is None
    assert "W100" not in by_id  # Way 100 belongs to the QTEST relation.

    from riverfahrplan.regional import RegionalDatasetIndex
    from riverfahrplan.graph import determine_main_way_ids
    subset = RegionalDatasetIndex(dataset).subset_for("W200")
    assert determine_main_way_ids(subset, "W200") == {200, 201}


def test_named_way_without_relation_renders_in_regional_site(tmp_path):
    from riverfahrplan.regional import build_regional_site
    from riverfahrplan.diagnose import diagnose

    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "dist"
    report = build_regional_site(dataset, output, WEB_DIR, wikidata_ids=["W200"])
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    catalogue = json.loads((output / "catalogue.geojson").read_text(encoding="utf-8"))
    entry = manifest["rivers"][0]
    assert (entry["river_id"], entry["wikidata_id"], entry["name"]) == (
        "W200", None, "Testbach"
    )
    assert diagnose(report, catalogue, manifest, osm_way_id=200)["status"] == "rendered"
    page = (output / "rivers" / "W200.html").read_text(encoding="utf-8")
    assert "#osm=way/200" in page
    assert "https://www.openstreetmap.org/way/200" in page


def test_osm_only_relation_inherits_flowing_type_from_untagged_main_ways(tmp_path):
    from riverfahrplan.osm import OsmRelation, OsmWay
    from riverfahrplan.regional import build_regional_site

    dataset = load_dataset_file(FIXTURE)
    dataset.ways[501] = OsmWay(501, [4, 5], {"name": "Graben", "source": "survey"})
    dataset.relations[951] = OsmRelation(
        951, {"type": "waterway", "waterway": "ditch", "name": "Graben"},
        [{"type": "way", "ref": 501, "role": ""}],
    )
    dataset.relations[952] = OsmRelation(
        952, {"type": "waterway", "waterway": "river", "name": "Seitenteil"},
        [{"type": "way", "ref": 200, "role": "side_stream"}],
    )
    dataset.relations[953] = OsmRelation(
        953, {"type": "waterway", "waterway": "derelict_canal", "name": "See"},
        [{"type": "way", "ref": 501, "role": "outer"}],
    )
    catalogue_ids = {
        feature["properties"].get("river_id")
        for feature in build_catalogue(dataset)["features"]
    }
    assert "R951" in catalogue_ids
    assert "R952" not in catalogue_ids
    assert "R953" not in catalogue_ids
    report = build_regional_site(
        dataset, tmp_path / "dist", WEB_DIR, wikidata_ids=["R951"], jobs=1,
    )
    assert report["summary"]["rendered_rivers"] == 1
    assert not any(
        finding["code"] == "unsupported_main_waterway_type"
        and finding.get("wikidata_id") == "R951"
        for finding in report["qa"]["findings"]
    )


def test_regional_site_sorts_same_named_wikidata_and_way_only_rivers(tmp_path):
    from riverfahrplan.regional import build_regional_site

    dataset = load_dataset_file(FIXTURE)
    dataset.ways[100].tags["name"] = "Testbach"
    dataset.relations[900].tags["name"] = "Testbach"
    output = tmp_path / "dist"
    report = build_regional_site(
        dataset, output, WEB_DIR, wikidata_ids=["QTEST", "W200"], jobs=1,
    )
    assert report["summary"]["rendered_rivers"] == 2
    assert (output / "build-report.json").is_file()
    assert (output / "build-metrics.json").is_file()
    index_path = output / "web-index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert index["rivers"]
    assert index["tiles"]
    assert (output / "catalogue-tiles").is_dir()
    index_path.unlink()
    prepare_web_site(WEB_DIR, output)
    assert json.loads(index_path.read_text(encoding="utf-8")) == index
    listing = (output / "rivers.html").read_text(encoding="utf-8")
    assert "rivers/QTEST.html" in listing
    assert "rivers/W200.html" in listing


@pytest.mark.parametrize("jobs", [1, 2])
def test_regional_resume_after_site_finalization_failure(tmp_path, monkeypatch, jobs):
    import riverfahrplan.regional as regional

    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "dist"
    options = {"wikidata_ids": ["QTEST", "W200"], "jobs": jobs}
    with monkeypatch.context() as patch:
        patch.setattr(regional, "prepare_web_site", lambda *args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            regional.build_regional_site(dataset, output, WEB_DIR, **options)
    assert (output / "manifest.json").is_file()
    assert not (output / "build-report.json").exists()

    with monkeypatch.context() as patch:
        patch.setattr(regional, "_render_river_case", lambda *args: 1 / 0)
        report = regional.build_regional_site(
            dataset, output, WEB_DIR, resume=True, **options,
        )
    assert report["summary"]["rendered_rivers"] == 2
    assert report["summary"]["reused_rivers"] == 2
    assert (output / "build-report.json").is_file()
    metrics = json.loads((output / "build-metrics.json").read_text(encoding="utf-8"))
    assert metrics["reused_rivers"] == 2


@pytest.mark.parametrize("jobs", [1, 2])
def test_way_only_branch_links_to_full_component_in_regional_site(tmp_path, jobs):
    from riverfahrplan.osm import OsmNode, OsmWay
    from riverfahrplan.regional import build_regional_site
    import xml.etree.ElementTree as ET

    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[6] = OsmNode(6, 9.98, 50.015)
    dataset.ways[201] = OsmWay(201, [6, 4], {
        "name": "Testbach", "waterway": "stream",
    })
    output = tmp_path / "dist"
    report = build_regional_site(
        dataset, output, WEB_DIR, wikidata_ids=["QTEST", "W200"], jobs=jobs,
    )
    assert report["summary"]["rendered_rivers"] == 2
    root = ET.parse(output / "rivers" / "QTEST" / "QTEST.svg").getroot()
    branch = root.find(".//*[@id='branch-way-200']")
    assert branch.get("data-river-id") == "W200"
    assert branch.find(".//*[@data-svg-href='W200.svg']") is not None
    assert branch.find(".//*[@href='W200.svg']") is None
    link = branch.find(".//*[@data-svg-href='W200.svg']")
    assert link.get("data-river-id") == "W200"
    assert link.get("role") == "link"


def test_catalogue_marks_missing_nested_relation_as_incomplete():
    dataset = load_dataset_file(FIXTURE)
    dataset.relations[900].members.append(
        {"type": "relation", "ref": 999, "role": "main_stream"}
    )

    catalogue = build_catalogue(dataset, set())

    feature = catalogue["features"][0]
    assert feature["properties"]["geometry_complete"] is False
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[10.0, 50.02], [10.0, 50.01], [10.0, 50.0]],
    }


def test_catalogue_region_filter_uses_actual_line_intersection():
    catalogue = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "waterway-QCROSSING",
                "bbox": [9.0, 50.0, 11.0, 50.0],
                "properties": {"wikidata_id": "QCROSSING"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[9.0, 50.0], [11.0, 50.0]],
                },
            },
            {
                "type": "Feature",
                "id": "waterway-QOUTSIDE",
                "bbox": [9.0, 51.0, 11.0, 51.0],
                "properties": {"wikidata_id": "QOUTSIDE"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[9.0, 51.0], [11.0, 51.0]],
                },
            },
        ],
    }

    filtered = filter_catalogue(catalogue, (9.9, 49.9, 10.1, 50.1))

    assert filtered["region_bbox"] == [9.9, 49.9, 10.1, 50.1]
    assert [feature["id"] for feature in filtered["features"]] == [
        "waterway-QCROSSING"
    ]
    assert filtered["bbox"] == [9.0, 50.0, 11.0, 50.0]


def test_parse_region_bbox_validates_coordinate_order():
    assert parse_region_bbox("9.8, 51.3, 11.7, 52.1") == (
        9.8,
        51.3,
        11.7,
        52.1,
    )
    with pytest.raises(argparse.ArgumentTypeError, match="MIN_LON < MAX_LON"):
        parse_region_bbox("11.7,51.3,9.8,52.1")
