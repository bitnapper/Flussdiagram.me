import argparse
import json
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.cache import JsonCache
from riverfahrplan.catalogue import (
    CATALOGUE_SCHEMA_VERSION,
    build_catalogue,
    filter_catalogue,
    parse_region_bbox,
)
from riverfahrplan.cli import default_cache_dir, default_svg_output, main, make_parser
from riverfahrplan.graph import build_graph, determine_main_way_ids
from riverfahrplan.geojson import GEOJSON_SCHEMA_VERSION, river_geojson
from riverfahrplan.hydrology import (
    _directed_side_stream_connections,
    build_river_model,
    classify_branch,
)
from riverfahrplan.manifest import MANIFEST_SCHEMA_VERSION, write_manifest
from riverfahrplan.model import RiverBranch, RiverEvent, RiverModel, RiverPassage
from riverfahrplan.osm import OsmNode, OsmWay
from riverfahrplan.overpass import DEFAULT_ENDPOINTS
from riverfahrplan.pipeline import (
    load_dataset_file,
    load_river_model_file,
    process,
    side_stream_relation_ids,
)
from riverfahrplan.pbf import (
    OSMIUM_FILTER_EXPRESSIONS,
    REGIONAL_FILTER_EXPRESSIONS,
    load_pbf_dataset,
    osmium_filter_command,
)
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.qa import (
    collect_osm_qa_findings,
    collect_structural_qa_findings,
)
from riverfahrplan.regional import RegionalDatasetIndex, build_regional_site
from riverfahrplan.resources import default_query_dir, default_web_dir
from riverfahrplan.svg_renderer import (
    DEFAULT_STYLESHEET,
    _branch_is_visible,
    _choose_label_side,
    _horizontal_flow_indicator,
    _spread_label_positions,
    render_svg,
)


FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
MULTIWAY_FIXTURE = Path(__file__).parent / "fixtures" / "multiway_side_stream.json"
QUERY_DIR = default_query_dir()
TEST_SERIES_SCRIPT = Path(__file__).parents[1] / "scripts" / "render-test-series.sh"
WEB_DIR = default_web_dir()
REGIONAL_SITE_SCRIPT = (
    Path(__file__).parents[1] / "scripts" / "build-regional-site.sh"
)
WHEEL_SMOKE_SCRIPT = Path(__file__).parents[1] / "scripts" / "smoke-test-wheel.sh"


def test_query_template(tmp_path):
    (tmp_path / "q.overpass").write_text("{{WIKIDATA_ID}}", encoding="utf-8")
    assert QueryLoader(tmp_path).render("q.overpass", WIKIDATA_ID="Q445057") == "Q445057"


def test_default_queries_are_packaged_resources():
    query = QueryLoader(QUERY_DIR).render(
        "main_river.overpass", WIKIDATA_ID="Q445057"
    )
    assert "Q445057" in query
    assert "{{WIKIDATA_ID}}" not in query


def test_development_cache_default_stays_in_checkout():
    assert default_cache_dir() == Path(__file__).parents[1] / "cache"


def test_render_test_series_script_is_valid_and_has_ten_cases():
    subprocess.run(["bash", "-n", TEST_SERIES_SCRIPT], check=True)
    script = TEST_SERIES_SCRIPT.read_text(encoding="utf-8")
    case_lines = [
        line
        for line in script.splitlines()
        if line
        and not line[0].isspace()
        and line.count("|") == 2
        and line.split("|", 2)[1].startswith("Q")
    ]
    assert len(case_lines) == 10
    assert "rehberger-graben|Q2138905|Rehberger Graben" in case_lines
    assert "sieberstollen|Q19921168|Sieberstollen" in case_lines
    assert "gruenhirscher-stollen|Q21707224|Grünhirscher Stollen" in case_lines
    assert 'runner=(uv run --project "$repo_root" riverfahrplan)' in script
    assert '"$repo_root/.venv/bin/riverfahrplan"' in script
    assert 'runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" riverfahrplan)' in script
    assert script.index("command -v uv") < script.index("command -v riverfahrplan")
    assert '--river-json-output "$case_dir/river.json"' in script
    assert '--osm-output "$case_dir/osm.json"' in script
    assert '--geojson-output "$case_dir/$wikidata_id.geojson"' in script
    assert 'manifest_runner=' in script
    assert 'catalogue_runner=' in script
    assert '--output "$output_dir/manifest.json"' in script
    assert 'manifest_case_dirs+=("$case_dir")' in script
    assert 'catalogue_osm_args+=(--osm-input "$case_dir/osm.json")' in script
    assert '--output "$output_dir/catalogue.geojson"' in script
    assert 'catalogue_args+=(--manifest "$output_dir/manifest.json")' in script
    assert 'cp -R -- "$repo_root/src/riverfahrplan/resources/web/." "$output_dir/"' in script
    assert '--river-json-input "$case_dir/river.json"' in script
    assert '--svg-output "$case_dir/$wikidata_id.svg"' in script
    assert '--svg-output "$case_dir/$wikidata_id-$mode.svg"' in script
    assert 'embedded --embedded' in script
    assert 'unlinked --waterway-link-mode none' in script
    assert "$case_dir/$mode.json" not in script


def test_wheel_smoke_script_checks_installed_resources():
    subprocess.run(["bash", "-n", WHEEL_SMOKE_SCRIPT], check=True)
    script = WHEEL_SMOKE_SCRIPT.read_text(encoding="utf-8")
    assert "pip wheel --no-deps" in script
    assert "pip install --no-deps" in script
    assert "default_query_dir" in script
    assert "default_web_dir" in script
    assert "module_path.is_relative_to(repository)" in script
    assert "module_path.is_relative_to(environment)" in script


def test_static_web_app_uses_local_oss_assets_and_generated_indexes():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    app = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    config = (WEB_DIR / "config.js").read_text(encoding="utf-8")

    assert 'href="vendor/leaflet.css"' in html
    assert 'src="vendor/leaflet.js"' in html
    assert "cdn" not in html.lower()
    assert "manifest.json" in config
    assert "catalogue.geojson" in config
    assert "zoomSnap: 0.25" in config
    assert "zoomSnap: config.zoomSnap" in app
    assert "L.geoJSON" in app
    assert "map.fitBounds" in app
    assert "map.invalidateSize" in app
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
    assert "https://www.wikidata.org/wiki/" in app
    assert "wikidataLink(river.wikidata_id)" in app
    assert "--side-panel-max-width: 52rem" in css
    assert "clamp(var(--side-panel-min-width), 50%, var(--side-panel-max-width))" in css
    assert "--diagram-fallback-width: 800px" in css
    assert "width: var(--diagram-native-width, var(--diagram-fallback-width))" in css
    assert ".diagram svg .event-label" in css
    assert "font-size: 16px" in css
    assert "body.river-selected .workspace" not in css
    assert (WEB_DIR / "vendor" / "leaflet.js").is_file()
    assert (WEB_DIR / "vendor" / "leaflet.css").is_file()
    licence = (WEB_DIR / "vendor" / "LEAFLET-LICENSE").read_text(
        encoding="utf-8"
    )
    assert "BSD 2-Clause License" in licence


def test_osm_dataset_merges_streamed_osm_xml():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes.clear()
    dataset.ways.clear()
    dataset.relations.clear()
    dataset.merge_xml(BytesIO(b"""<?xml version='1.0' encoding='UTF-8'?>
<osm version='0.6'>
  <node id='1' lat='51.0' lon='10.0'><tag k='name' v='Quelle'/></node>
  <node id='2' lat='50.9' lon='10.1'/>
  <way id='10'><nd ref='1'/><nd ref='2'/><tag k='waterway' v='river'/></way>
  <relation id='20'>
    <member type='way' ref='10' role='main_stream'/>
    <tag k='type' v='waterway'/><tag k='wikidata' v='QXML'/>
  </relation>
</osm>"""))

    assert dataset.nodes[1].tags == {"name": "Quelle"}
    assert dataset.ways[10].node_ids == [1, 2]
    assert dataset.ways[10].tags == {"waterway": "river"}
    assert dataset.relations[20].members == [
        {"type": "way", "ref": 10, "role": "main_stream"}
    ]


def test_pbf_adapter_streams_osmium_output_into_catalogue(tmp_path):
    pbf_path = tmp_path / "region.osm.pbf"
    pbf_path.write_bytes(b"placeholder")
    fake_osmium = tmp_path / "osmium"
    fake_osmium.write_text(
        """#!/usr/bin/env python3
print(\"\"\"<osm version='0.6'>
<node id='1' lat='51.0' lon='10.0'/>
<node id='2' lat='50.9' lon='10.1'/>
<way id='10'><nd ref='1'/><nd ref='2'/><tag k='waterway' v='river'/></way>
<relation id='20'><member type='way' ref='10' role='main_stream'/>
<tag k='type' v='waterway'/><tag k='waterway' v='river'/>
<tag k='name' v='XML River'/><tag k='wikidata' v='QXML'/></relation>
</osm>\"\"\")
""",
        encoding="utf-8",
    )
    fake_osmium.chmod(0o755)

    dataset = load_pbf_dataset(pbf_path, fake_osmium)
    catalogue = build_catalogue(dataset)

    assert catalogue["features"][0]["properties"]["wikidata_id"] == "QXML"
    assert catalogue["features"][0]["properties"]["geometry_complete"] is True
    command = osmium_filter_command(pbf_path, fake_osmium)
    assert command[-3:] == list(OSMIUM_FILTER_EXPRESSIONS)
    assert command[1:3] == ["tags-filter", "--no-progress"]


def test_pbf_adapter_reports_missing_osmium(tmp_path):
    pbf_path = tmp_path / "region.osm.pbf"
    pbf_path.write_bytes(b"placeholder")

    with pytest.raises(OSError, match="osmium executable not found"):
        load_pbf_dataset(pbf_path, tmp_path / "missing-osmium")


def test_regional_pbf_filter_loads_analysis_objects():
    command = osmium_filter_command(
        Path("region.osm.pbf"),
        expressions=REGIONAL_FILTER_EXPRESSIONS,
    )

    assert command[-len(REGIONAL_FILTER_EXPRESSIONS):] == list(
        REGIONAL_FILTER_EXPRESSIONS
    )
    assert "w/waterway" in command
    assert "wr/natural=water" in command
    assert "w/barrier=weir,dam" in command


def test_regional_index_excludes_unconnected_waterways():
    dataset = load_dataset_file(FIXTURE)
    dataset.nodes[9991] = OsmNode(9991, 12.0, 52.0)
    dataset.nodes[9992] = OsmNode(9992, 12.1, 52.1)
    dataset.ways[999] = OsmWay(
        999,
        [9991, 9992],
        {"waterway": "stream", "name": "Unconnected"},
    )

    subset = RegionalDatasetIndex(dataset).subset_for("QTEST")

    assert 100 in subset.ways
    assert 999 not in subset.ways
    assert 9991 not in subset.nodes


def test_regional_build_writes_partial_static_site_and_report(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    output_dir = tmp_path / "dist"

    report = build_regional_site(
        dataset,
        output_dir,
        WEB_DIR,
        wikidata_ids=["QTEST", "QMISSING"],
        source_names=["fixture.osm.pbf"],
        region_bbox=(9.9, 49.9, 10.1, 50.1),
    )

    assert report["summary"] == {
        "catalogue_rivers": 1,
        "requested_rivers": 2,
        "rendered_rivers": 1,
        "failed_rivers": 1,
        "incomplete_catalogue_geometries": 0,
    }
    assert report["sources"] == ["fixture.osm.pbf"]
    assert report["schema_version"] == 2
    assert report["selection"] == {
        "region_bbox": [9.9, 49.9, 10.1, 50.1],
        "source_catalogue_rivers": 1,
    }
    assert report["qa"] == {
        "summary": {"findings": 0, "errors": 0, "warnings": 0},
        "findings": [],
    }
    assert [result["status"] for result in report["rivers"]] == ["error", "ok"]
    assert (output_dir / "manifest.json").is_file()
    assert (output_dir / "catalogue.geojson").is_file()
    assert (output_dir / "build-report.json").is_file()
    assert (output_dir / "index.html").is_file()
    assert (output_dir / "vendor" / "leaflet.js").is_file()
    case_dir = output_dir / "rivers" / "QTEST"
    assert (case_dir / "river.json").is_file()
    assert (case_dir / "QTEST.geojson").is_file()
    assert (case_dir / "QTEST.svg").is_file()
    assert (case_dir / "QTEST-embedded.svg").is_file()
    manifest = json.loads((output_dir / "manifest.json").read_text())
    assert manifest["rivers"][0]["wikidata_id"] == "QTEST"
    catalogue = json.loads((output_dir / "catalogue.geojson").read_text())
    assert catalogue["region_bbox"] == [9.9, 49.9, 10.1, 50.1]
    assert catalogue["features"][0]["properties"]["diagram_available"] is True


def test_regional_site_script_builds_deployable_directory():
    subprocess.run(["bash", "-n", REGIONAL_SITE_SCRIPT], check=True)
    script = REGIONAL_SITE_SCRIPT.read_text(encoding="utf-8")
    assert '--pbf-input "$pbf_input"' in script
    assert "--pbf-input OTHER.osm.pbf" in script
    assert '--manifest "$output_dir/manifest.json"' in script
    assert '--output "$output_dir/catalogue.geojson"' in script
    assert 'cp -R -- "$repo_root/src/riverfahrplan/resources/web/." "$output_dir/"' in script


def test_connected_waterways_expands_collected_objects():
    query = QueryLoader(QUERY_DIR).render(
        "connected_waterways.overpass",
        WIKIDATA_ID="Q445057",
    )
    assert 'rel(bw.direct_waterways)["type"="waterway"]' in query
    assert "way(r.waterway_relations)->.relation_member_waterways;" not in query
    assert "way(bn.waterway_nodes_2)" in query
    assert ".waterway_relations out body;" in query
    assert "  .water_relations;\n);\n(._;>;);\nout body;" in query


def test_feature_query_loads_linear_features_and_water_areas():
    query = QueryLoader(QUERY_DIR).render(
        "features.overpass",
        WIKIDATA_ID="Q445057",
    )
    assert 'way(bn.main_nodes)["waterway"~"^(weir|dam|rapids)$"]' in query
    assert 'way(bn.main_nodes)["barrier"~"^(weir|dam)$"]' in query
    assert 'way(bn.main_nodes)["natural"="water"]' in query
    assert 'rel(bw.features)["type"="multipolygon"]["natural"="water"]' in query
    assert ".main_nodes is_in->.containing_areas;" in query
    assert 'way(pivot.containing_areas)["natural"="water"]' in query
    assert 'way(bn.water_boundary_nodes)["waterway"~"^(weir|dam)$"]' in query
    assert ".containing_waters;" in query
    assert ".water_boundary_features;" in query
    assert "(._;>;);\nout body;" in query


def test_side_stream_relation_query_is_targeted():
    query = QueryLoader(QUERY_DIR).render(
        "side_stream_relations.overpass",
        RELATION_IDS="901,902",
    )
    assert "relation(id:901,902)" in query
    assert "way(r.side_stream_relations)" in query


def test_cache_roundtrip(tmp_path):
    cache = JsonCache(tmp_path)
    data = {"elements": []}
    cache.save("Q1", "q", "abc", data)
    assert cache.load("Q1", "q", "abc") == data


def test_river_model_json_roundtrip_can_be_rendered_without_osm(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    model_path = tmp_path / "river.json"
    model_path.write_text(
        json.dumps(model.as_dict(), ensure_ascii=False),
        encoding="utf-8",
    )

    restored = load_river_model_file(model_path)
    assert restored == model
    output = tmp_path / "debug.svg"
    render_svg(restored, output, debug=True)
    assert 'id="debug-card-layer"' in output.read_text(encoding="utf-8")


def test_osm_qa_finds_clear_main_relation_topology_errors(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.00},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 10.0, "lat": 50.02},
        {"type": "node", "id": 4, "lon": 10.0, "lat": 50.03},
        {"type": "node", "id": 10, "lon": 11.0, "lat": 51.00},
        {"type": "node", "id": 11, "lon": 11.0, "lat": 51.001},
        {"type": "way", "id": 100, "nodes": [4, 3], "tags": {"waterway": "river"}},
        # This middle segment is ordered upstream while its neighbours point
        # downstream, so the relation still supplies an unambiguous mouth.
        {"type": "way", "id": 101, "nodes": [2, 3], "tags": {"waterway": "river"}},
        {"type": "way", "id": 102, "nodes": [2, 1], "tags": {"waterway": "river"}},
        {"type": "way", "id": 200, "nodes": [10, 11, 9999], "tags": {"waterway": "river"}},
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QQA",
                "name": "QA-Fluss",
            },
            "members": [
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 101, "role": "main_stream"},
                {"type": "way", "ref": 102, "role": "main_stream"},
                {"type": "way", "ref": 200, "role": "main_stream"},
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 999, "role": "main_stream"},
            ],
        },
    ]
    fixture = tmp_path / "qa-errors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QQA")
    model = build_river_model(dataset, result, "QQA")
    findings = collect_osm_qa_findings(dataset, result, model)
    codes = {finding.code for finding in findings}

    assert "missing_main_relation_members" in codes
    assert "duplicate_main_relation_members" in codes
    assert "missing_main_way_nodes" in codes
    assert "disconnected_main_relation" in codes
    assert "reversed_main_way" in codes

    messages = []
    process(
        "QQA",
        dataset,
        tmp_path / "qa-river.json",
        tmp_path / "qa.svg",
        progress=messages.append,
    )
    assert any(
        message.startswith("QA-Hinweis [disconnected_main_relation]:")
        for message in messages
    )


def test_osm_qa_reports_named_waterway_without_wikidata(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 200
    )["tags"]["name"] = "Schmidtstalbach"
    data["elements"].append(
        {
            "type": "relation",
            "id": 19145558,
            "tags": {
                "type": "waterway",
                "waterway": "stream",
                "name": "Schmidtstalbach",
            },
            "members": [{"type": "way", "ref": 200, "role": ""}],
        }
    )
    fixture = tmp_path / "schmidtstalbach.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    findings = collect_osm_qa_findings(dataset, result, model)
    candidates = [
        finding
        for finding in findings
        if finding.code == "named_waterway_without_wikidata"
    ]
    schmidtstalbach = [
        finding for finding in candidates if "Schmidtstalbach" in finding.message
    ]
    assert len(schmidtstalbach) == 1
    assert "OSM-Relation 19145558" in schmidtstalbach[0].message

    dataset.ways[200].tags["wikidata"] = "Q123456"
    findings = collect_osm_qa_findings(dataset, result, model)
    assert not any(
        finding.code == "named_waterway_without_wikidata"
        and "Schmidtstalbach" in finding.message
        for finding in findings
    )


def test_structural_qa_reports_relation_without_main_stream(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"][0]["role"] = "side_stream"
    fixture = tmp_path / "only-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    findings = collect_structural_qa_findings(dataset, {"QTEST"})

    assert len(findings) == 1
    assert findings[0].as_dict() == {
        "code": "waterway_relation_without_main_stream",
        "severity": "error",
        "message": (
            "OSM-Relation 900 besitzt 1 Nebenlauf-Way-Mitglieder "
            "(1 side_stream), aber keinen Hauptlauf mit leerer Rolle oder "
            "role=main_stream"
        ),
        "wikidata_id": "QTEST",
        "object_type": "relation",
        "osm_id": 900,
        "details": {
            "main_way_members": 0,
            "side_way_members": 1,
            "member_roles": {"side_stream": 1},
        },
    }


def test_structural_qa_reports_member_integrity_problems(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.0},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {
            "type": "way",
            "id": 100,
            "nodes": [2, 1],
            "tags": {"waterway": "river"},
        },
        {
            "type": "way",
            "id": 101,
            "nodes": [2, 999],
            "tags": {"highway": "service"},
        },
        {
            "type": "way",
            "id": 102,
            "nodes": [2, 1],
            "tags": {"waterway": "stream"},
        },
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QQA",
                "name": "QA-Fluss",
            },
            "members": [
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 100, "role": "main_stream"},
                {"type": "way", "ref": 101, "role": "main_stream"},
                {"type": "way", "ref": 102, "role": "mystery"},
                {"type": "way", "ref": 999, "role": "side_stream"},
            ],
        },
    ]
    fixture = tmp_path / "structural-errors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    findings = collect_structural_qa_findings(dataset, {"QQA"})
    codes = {finding.code for finding in findings}

    assert codes == {
        "duplicate_main_relation_members",
        "missing_main_relation_members",
        "missing_main_way_nodes",
        "unknown_waterway_member_role",
        "unsupported_main_waterway_type",
    }


def test_regional_report_keeps_preflight_finding_for_failed_river(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"][0]["role"] = "side_stream"
    fixture = tmp_path / "failed-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)

    report = build_regional_site(
        dataset,
        tmp_path / "dist",
        WEB_DIR,
        wikidata_ids=["QTEST"],
    )

    assert report["summary"]["rendered_rivers"] == 0
    assert report["summary"]["failed_rivers"] == 1
    assert report["rivers"][0]["message"] == "No main-river edges were found"
    assert report["qa"]["summary"] == {
        "findings": 1,
        "errors": 1,
        "warnings": 0,
    }
    assert report["qa"]["findings"][0]["code"] == (
        "waterway_relation_without_main_stream"
    )


def test_overpass_api_de_is_first_endpoint():
    assert DEFAULT_ENDPOINTS[0] == "https://overpass-api.de/api/interpreter"


def test_cli_presentation_options_default_off():
    args = make_parser().parse_args(["QTEST"])
    assert not args.show_unnamed_tributaries
    assert not args.show_fish_passes
    assert not args.legend
    assert args.layout_preset == "compact"
    assert args.vertical_scale == "uniform"
    assert args.stylesheet is None
    assert args.stylesheet_reference is None
    assert args.geojson_output is None

    args = make_parser().parse_args(
        [
            "QTEST",
            "--show-unnamed-tributaries",
            "--show-fish-passes",
            "--legend",
            "--layout-preset",
            "wide",
            "--vertical-scale",
            "proportional",
            "--stylesheet",
            "custom.css",
        ]
    )
    assert args.show_unnamed_tributaries
    assert args.show_fish_passes
    assert args.legend
    assert args.layout_preset == "wide"
    assert args.vertical_scale == "proportional"
    assert args.stylesheet == Path("custom.css")
    assert args.stylesheet_reference is None

    referenced = make_parser().parse_args(
        ["QTEST", "--stylesheet-reference", "https://example.org/river.css"]
    )
    assert referenced.stylesheet is None
    assert referenced.stylesheet_reference == "https://example.org/river.css"

    with pytest.raises(SystemExit):
        make_parser().parse_args(
            [
                "QTEST",
                "--stylesheet",
                "custom.css",
                "--stylesheet-reference",
                "river.css",
            ]
        )


def test_cli_json_names_are_explicit_and_old_names_remain_aliases():
    explicit = make_parser().parse_args(
        [
            "QTEST",
            "--osm-input",
            "osm.json",
            "--osm-output",
            "merged-osm.json",
            "--river-json-output",
            "river.json",
            "--geojson-output",
            "river.geojson",
        ]
    )
    assert explicit.osm_input == Path("osm.json")
    assert explicit.osm_output == Path("merged-osm.json")
    assert explicit.river_json_output == Path("river.json")
    assert explicit.geojson_output == Path("river.geojson")

    legacy = make_parser().parse_args(
        [
            "QTEST",
            "--input-json",
            "osm.json",
            "--save-osm-json",
            "merged-osm.json",
            "--json-output",
            "river.json",
        ]
    )
    assert legacy.osm_input == explicit.osm_input
    assert legacy.osm_output == explicit.osm_output
    assert legacy.river_json_output == explicit.river_json_output

    rendered = make_parser().parse_args(
        ["--river-json-input", "river.json", "--svg-output", "debug.svg"]
    )
    assert rendered.river_json_input == Path("river.json")
    assert rendered.svg_output == Path("debug.svg")


def test_default_svg_names_use_wikidata_id_and_render_mode():
    assert default_svg_output("Q1234") == Path("Q1234.svg")
    assert default_svg_output("Q1234", debug=True) == Path("Q1234-debug.svg")
    assert default_svg_output("Q1234", embedded=True, link_mode="host") == Path(
        "Q1234-embedded.svg"
    )
    assert default_svg_output("Q1234", link_mode="none") == Path(
        "Q1234-unlinked.svg"
    )


def test_cli_uses_model_wikidata_id_for_default_svg_name(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "riverfahrplan",
            "QTEST",
            "--osm-input",
            str(FIXTURE),
            "--quiet",
        ],
    )
    assert main() == 0
    assert (tmp_path / "QTEST.svg").exists()
    assert (tmp_path / "river.json").exists()

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "riverfahrplan",
            "--river-json-input",
            "river.json",
            "--embedded",
            "--quiet",
        ],
    )
    assert main() == 0
    embedded = tmp_path / "QTEST-embedded.svg"
    assert embedded.exists()
    svg = embedded.read_text(encoding="utf-8")
    assert 'data-embedded="true"' in svg
    assert 'data-waterway-link-mode="host"' in svg
    assert 'id="river-title"' not in svg


def test_event_label_side_prefers_less_crowded_area():
    candidates = {
        -1: [("left-a", 100), ("left-b", 125)],
        1: [("right-far-away", 400)],
    }
    assert _choose_label_side(candidates, 112, -1) == 1

    empty = {-1: [], 1: []}
    assert _choose_label_side(empty, 112, -1) == -1
    assert _choose_label_side(empty, 112, 1) == 1


def test_unnamed_tributaries_hidden_by_default():
    unnamed_tributary = SimpleNamespace(
        kind="tributary", label=None, waterway_type="stream"
    )
    named_tributary = SimpleNamespace(
        kind="tributary", label="Testbach", waterway_type="stream"
    )
    unnamed_distributary = SimpleNamespace(
        kind="distributary", label=None, waterway_type="canal"
    )

    assert not _branch_is_visible(unnamed_tributary)
    assert _branch_is_visible(unnamed_tributary, show_unnamed_tributaries=True)
    assert _branch_is_visible(named_tributary)
    assert _branch_is_visible(unnamed_distributary)


def test_fish_passes_hidden_by_default_and_use_vector_symbol_when_enabled(tmp_path):
    fish_pass = RiverBranch(
        way_id=900,
        kind="side_stream",
        label="Fischtreppe",
        junction_node_id=2,
        junction_km=4,
        side="right",
        rejoin_node_id=3,
        rejoin_km=6,
        waterway_type="fish_pass",
        connections=[
            {"node_id": 2, "km": 4, "role": "outlet"},
            {"node_id": 3, "km": 6, "role": "inlet"},
        ],
        path_node_ids=[2, 20, 3],
    )
    model = RiverModel(
        wikidata_id="QFISH",
        name="Fischpasstest",
        mouth_node_id=1,
        source_node_id=4,
        main_length_km=10,
        main_path=[1, 2, 3, 4],
        events=[
            RiverEvent(1, 0, "mouth", "", osm_id=1),
            RiverEvent(5, 5, "fish_pass", "Fischaufstieg", osm_id=5),
            RiverEvent(4, 10, "source", "", osm_id=4),
        ],
        branches=[fish_pass],
    )

    assert not _branch_is_visible(fish_pass)
    assert _branch_is_visible(fish_pass, show_fish_passes=True)

    hidden_output = tmp_path / "fish-pass-hidden.svg"
    render_svg(model, hidden_output)
    hidden = hidden_output.read_text(encoding="utf-8")
    assert 'id="branch-way-900"' not in hidden
    assert 'id="event-node-5"' not in hidden
    assert "Fischtreppe" not in hidden
    assert "Fischaufstieg" not in hidden

    visible_output = tmp_path / "fish-pass-visible.svg"
    render_svg(model, visible_output, show_fish_passes=True, legend=True)
    visible = visible_output.read_text(encoding="utf-8")
    assert 'id="branch-way-900"' in visible
    assert "branch-fish-pass" in visible
    assert 'id="fish-pass-symbol-way-900"' in visible
    assert 'id="event-node-5"' in visible
    assert 'id="event-symbol-node-5"' in visible
    assert 'class="fish-pass-symbol-body"' in visible
    assert ">Fischpass</text>" in visible


def test_horizontal_chevron_geometry_matches_flow_direction():
    right = _horizontal_flow_indicator(0, 100, 50, "right", 5, "right", "test")
    left = _horizontal_flow_indicator(0, 100, 50, "left", 5, "left", "test")

    assert 'flow-right' in right
    assert 'flow-chevron-band-top' in right
    assert 'skewX(35)' in right
    assert 'flow-chevron-band-bottom' in right
    assert 'skewX(-35)' in right

    assert 'flow-left' in left
    assert 'flow-chevron-band-top' in left
    assert 'skewX(-35)' in left
    assert 'flow-chevron-band-bottom' in left
    assert 'skewX(35)' in left


def test_graph_and_model():
    dataset = load_dataset_file(FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.mouth_node_id == 1
    assert model.source_node_id == 3
    assert model.main_length_km > 2

    events = {event.node_id: event for event in model.events}
    assert events[2].kind == "weir"
    assert events[2].label == "Testwehr"
    assert all("Verzweigung" not in event.label for event in model.events)

    branches = {branch.label: branch for branch in model.branches if branch.label}
    assert branches["Testbach"].kind == "tributary"
    assert branches["Testbach"].side == "left"

    assert model.mouth_receiver is not None
    assert model.mouth_receiver.object_type == "way"
    assert model.mouth_receiver.osm_id == 300
    assert model.mouth_receiver.name == "Testarm"
    assert model.mouth_receiver.kind == "river"
    assert model.mouth_receiver.bank == "left"
    assert model.mouth_receiver.wikidata_id is None
    assert 300 in model.metadata["suppressed_mouth_way_ids"]
    assert all(branch.way_id != 300 for branch in model.branches)


def test_mouth_receiver_uses_waterway_relation_for_name_and_link(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    dataset.ways[300].tags.pop("name")
    relation_type = type(dataset.relations[900])
    dataset.relations[901] = relation_type(
        901,
        {
            "type": "waterway",
            "waterway": "river",
            "name": "Empfängerfluss",
            "wikidata": "QRECEIVER",
        },
        [{"type": "way", "ref": 300, "role": "main_stream"}],
    )

    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.mouth_receiver is not None
    assert model.mouth_receiver.name == "Empfängerfluss"
    assert model.mouth_receiver.wikidata_id == "QRECEIVER"

    direct_output = tmp_path / "direct.svg"
    render_svg(model, direct_output)
    direct = direct_output.read_text(encoding="utf-8")
    assert 'data-wikidata-id="QRECEIVER"' in direct
    assert 'href="QRECEIVER.svg"' in direct
    assert 'data-osm-way-id="300"' in direct

    host_output = tmp_path / "host.svg"
    render_svg(
        model,
        host_output,
        embedded=True,
        waterway_link_mode="host",
    )
    host = host_output.read_text(encoding="utf-8")
    assert 'class="waterway-link waterway-link-host"' in host
    assert 'data-wikidata-id="QRECEIVER"' in host
    assert 'role="link" tabindex="0"' in host


def test_relation_side_stream_role_overrides_way_wikidata(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.02},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30],
                "tags": {
                    "waterway": "river",
                    "name": "Seitenlauf",
                    "wikidata": "QTEST",
                },
            },
        ]
    )
    relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 900
    )
    relation["members"].append(
        {"type": "way", "ref": 500, "role": "side_stream"}
    )
    fixture = tmp_path / "wikidata-side-stream.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)

    assert determine_main_way_ids(dataset, "QTEST") == {100}


def test_main_path_crosses_reservoir_flowline_and_pressurised_ways(tmp_path):
    elements = [
        {"type": "node", "id": node_id, "lon": 10.0, "lat": 50 + node_id / 100}
        for node_id in range(1, 7)
    ]
    elements.extend(
        [
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 101,
                "nodes": [3, 2],
                "tags": {"waterway": "flowline", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 102,
                "nodes": [4, 3],
                "tags": {
                    "waterway": "pressurised",
                    "man_made": "pipeline",
                    "name": "Testfluss",
                },
            },
            {
                "type": "way",
                "id": 103,
                "nodes": [5, 4],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 104,
                "nodes": [6, 5],
                "tags": {"waterway": "unbekannter_typ", "name": "Testfluss"},
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "wikidata": "QTEST",
                    "name": "Testfluss",
                },
                "members": [
                    {"type": "way", "ref": way_id, "role": "main_stream"}
                    for way_id in range(100, 105)
                ],
            },
        ]
    )
    fixture = tmp_path / "reservoir-main-connectors.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.source_node_id == 5
    assert {101, 102}.issubset(result.main_way_ids)
    assert all(
        any(way_id in result.graph[a][b]["way_ids"] for a, b in result.main_edge_keys)
        for way_id in (101, 102)
    )
    findings = collect_osm_qa_findings(dataset, result, model)
    unsupported = [
        finding
        for finding in findings
        if finding.code == "unsupported_main_waterway_type"
    ]
    assert len(unsupported) == 1
    assert "OSM-Way 104" in unsupported[0].message
    assert "waterway=unbekannter_typ" in unsupported[0].message


def test_main_path_continues_from_flowline_into_underground_river_pipeline(tmp_path):
    """A Söse-style flowline/pipeline transition must not become the source."""
    elements = [
        {"type": "node", "id": node_id, "lon": 10.0, "lat": 50 + node_id / 100}
        for node_id in range(1, 5)
    ]
    elements.extend(
        [
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 101,
                "nodes": [3, 2],
                "tags": {"waterway": "flowline", "name": "Testfluss"},
            },
            {
                "type": "way",
                "id": 102,
                "nodes": [4, 3],
                "tags": {
                    "waterway": "river",
                    "man_made": "pipeline",
                    "location": "underground",
                    "name": "Testfluss",
                },
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "wikidata": "QTEST",
                    "name": "Testfluss",
                },
                "members": [
                    {"type": "way", "ref": way_id, "role": "main_stream"}
                    for way_id in (100, 101, 102)
                ],
            },
        ]
    )
    fixture = tmp_path / "flowline-underground-river.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert model.source_node_id == 4
    assert {100, 101, 102} == result.main_way_ids
    assert len(model.main_path) == 4


def test_closed_water_area_at_source_is_rendered_as_source_waterbody(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Testteich",
                    "wikidata": "QWATER",
                },
            },
            {
                "type": "way",
                "id": 501,
                "nodes": [32, 3],
                "tags": {"waterway": "stream", "name": "Kein Quellgewässer"},
            },
            {"type": "node", "id": 32, "lon": 10.0, "lat": 50.03},
        ]
    )
    fixture = tmp_path / "source-waterbody.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is not None
    assert model.source_waterbody.object_type == "way"
    assert model.source_waterbody.osm_id == 500
    assert model.source_waterbody.name == "Testteich"
    assert model.source_waterbody.kind == "reservoir"
    assert model.metadata["source_waterbody_candidates"] == [
        {
            "object_type": "way",
            "osm_id": 500,
            "name": "Testteich",
            "kind": "reservoir",
        }
    ]

    output = tmp_path / "source-waterbody.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="source-waterbody-way-500"' in svg
    assert 'data-osm-way-id="500"' in svg
    assert 'id="source-waterbody-label"' in svg
    assert "Testteich" in svg
    assert "Quellgewässer (Stausee)" in svg
    assert 'href="https://www.openstreetmap.org/way/500"' in svg
    assert '<path id="source-waterbody-shape"' in svg
    assert 'd="M 310 109.00 A 90 16 0 0 0 490 109.00"' in svg
    assert '<rect id="source-waterbody-shape"' not in svg
    assert 'id="main-stem" class="river main-stem" x1="400" y1="125.00"' in svg
    assert (
        'class="source-waterbody-shape receiver-area" '
        'd="M 60 626 A 27.5 7 0 0 0 115 626"' in svg
    )
    assert svg.index('id="source-waterbody-way-500"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-3"')

    geojson = river_geojson(model, dataset)
    source_feature = next(
        feature
        for feature in geojson["features"]
        if feature["id"] == "diagram-source-waterbody-way-500"
    )
    assert source_feature["properties"]["osm_way_ids"] == [500]
    assert source_feature["geometry"] == {
        "type": "Polygon",
        "coordinates": [
            [
                [10.0, 50.02],
                [9.99, 50.025],
                [10.01, 50.025],
                [10.0, 50.02],
            ]
        ],
    }

    data["elements"] = [
        element
        for element in data["elements"]
        if not (element["type"] == "way" and element["id"] == 500)
    ]
    linear_only_fixture = tmp_path / "linear-source-waterway.json"
    linear_only_fixture.write_text(json.dumps(data), encoding="utf-8")
    linear_only_dataset = load_dataset_file(linear_only_fixture)
    linear_only_model = build_river_model(
        linear_only_dataset,
        build_graph(linear_only_dataset, "QTEST"),
        "QTEST",
    )
    assert linear_only_model.source_waterbody is None


def test_water_multipolygon_at_source_uses_relation_identity(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {"natural": "water", "name": "Rand-Way"},
            },
            {
                "type": "relation",
                "id": 950,
                "tags": {
                    "type": "multipolygon",
                    "natural": "water",
                    "water": "lake",
                    "name": "Relationssee",
                },
                "members": [{"type": "way", "ref": 500, "role": "outer"}],
            },
        ]
    )
    fixture = tmp_path / "source-water-relation.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is not None
    assert model.source_waterbody.object_type == "relation"
    assert model.source_waterbody.osm_id == 950
    assert model.source_waterbody.name == "Relationssee"
    assert model.metadata["source_waterbody_candidates"] == [
        {
            "object_type": "relation",
            "osm_id": 950,
            "name": "Relationssee",
            "kind": "lake",
        }
    ]

    geojson = river_geojson(model, dataset)
    source_feature = next(
        feature
        for feature in geojson["features"]
        if feature["id"] == "diagram-source-waterbody-relation-950"
    )
    assert source_feature["properties"]["osm_relation_ids"] == [950]
    assert source_feature["geometry"]["type"] == "Polygon"


def test_river_area_at_source_is_not_a_source_waterbody(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.025},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.025},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 31, 3],
                "tags": {
                    "natural": "water",
                    "water": "river",
                    "name": "Flussbett",
                },
            },
            {
                "type": "relation",
                "id": 950,
                "tags": {
                    "type": "multipolygon",
                    "natural": "water",
                    "water": "river",
                    "name": "Flussbett-Relation",
                },
                "members": [{"type": "way", "ref": 500, "role": "outer"}],
            },
        ]
    )
    fixture = tmp_path / "source-river-area.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    assert model.source_waterbody is None
    assert model.metadata["source_waterbody_candidates"] == []


def _linear_feature_fixture(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    main_way = next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 100
    )
    main_way["nodes"] = [3, 6, 2, 1]
    data["elements"].extend(
        [
            {"type": "node", "id": 6, "lon": 10.0, "lat": 50.019},
            {"type": "node", "id": 30, "lon": 9.99, "lat": 50.0195},
            {"type": "node", "id": 31, "lon": 10.01, "lat": 50.0195},
            {
                "type": "way",
                "id": 500,
                "nodes": [3, 30, 6, 31, 3],
                "tags": {"waterway": "dam", "name": "Vorstaumauer"},
            },
            {
                "type": "way",
                "id": 600,
                "nodes": [2, 30, 6, 31, 2],
                "tags": {
                    "natural": "water",
                    "water": "reservoir",
                    "name": "Vorsperre",
                },
            },
        ]
    )
    fixture = tmp_path / "linear-features.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    return fixture


def test_dam_way_is_projected_event_and_not_a_waterway_branch(tmp_path):
    dataset = load_dataset_file(_linear_feature_fixture(tmp_path))
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert all(
        500 not in edge_data["way_ids"]
        for _a, _b, edge_data in result.graph.edges(data=True)
    )
    assert all(branch.way_id != 500 for branch in model.branches)
    dam = next(event for event in model.events if event.osm_id == 500)
    assert dam.node_id is None
    assert dam.object_type == "way"
    assert dam.kind == "dam"
    assert dam.label == "Vorstaumauer"
    assert dam.match_method == "shared_main_nodes"
    assert dam.matched_node_ids == [6, 3]
    assert dam.km == pytest.approx(sum(dam.matched_km_range) / 2)

    output = tmp_path / "dam.svg"
    render_svg(model, output, debug=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="event-way-500"' in svg
    assert 'id="event-symbol-way-500"' in svg
    assert 'id="debug-card-event-way-500"' in svg
    assert 'href="https://www.openstreetmap.org/way/500"' in svg
    assert "Trefferintervall:" in svg
    assert 'id="branch-way-500"' not in svg


def test_through_waterbody_is_a_passage_behind_main_stem(tmp_path):
    dataset = load_dataset_file(_linear_feature_fixture(tmp_path))
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    assert passage.object_type == "way"
    assert passage.kind == "reservoir"
    assert passage.label == "Vorsperre"
    assert passage.downstream_node_id == 2
    assert passage.upstream_node_id == 6
    assert passage.downstream_km < passage.upstream_km
    assert passage.matched_node_ids == [2, 6]

    output = tmp_path / "passage.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="passage-layer"' in svg
    assert 'id="passage-way-600"' in svg
    assert 'class="passage-shape passage-shape-reservoir"' in svg
    assert "Vorsperre" in svg
    assert 'id="debug-card-passage-way-600"' in svg
    assert 'href="https://www.openstreetmap.org/way/600"' in svg
    assert "Durchflossen: Stausee" in svg
    assert svg.index('id="passage-way-600"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-way-500"')


def test_containing_waterbody_and_boundary_dam_match_without_main_nodes(tmp_path):
    elements = [
        {"type": "node", "id": 1, "lon": 10.0, "lat": 50.00},
        {"type": "node", "id": 2, "lon": 10.0, "lat": 50.01},
        {"type": "node", "id": 3, "lon": 10.0, "lat": 50.02},
        {"type": "node", "id": 4, "lon": 10.0, "lat": 50.03},
        {"type": "node", "id": 10, "lon": 9.99, "lat": 50.005},
        {"type": "node", "id": 11, "lon": 10.01, "lat": 50.005},
        {"type": "node", "id": 12, "lon": 9.99, "lat": 50.025},
        {"type": "node", "id": 13, "lon": 10.01, "lat": 50.025},
        {
            "type": "way",
            "id": 100,
            "nodes": [4, 3, 2, 1],
            "tags": {"waterway": "river", "name": "Testfluss"},
        },
        {
            "type": "way",
            "id": 600,
            "nodes": [10, 12, 13, 11, 10],
            "tags": {
                "natural": "water",
                "water": "reservoir",
                "name": "Umschließender Stausee",
            },
        },
        {
            "type": "way",
            "id": 500,
            "nodes": [10, 11],
            "tags": {"waterway": "dam", "name": "Abschlussdamm"},
        },
        {
            "type": "relation",
            "id": 900,
            "tags": {
                "type": "waterway",
                "waterway": "river",
                "wikidata": "QTEST",
                "name": "Testfluss",
            },
            "members": [{"type": "way", "ref": 100, "role": "main_stream"}],
        },
    ]
    fixture = tmp_path / "containing-waterbody.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    assert passage.match_method == "contained_main_nodes"
    assert passage.matched_node_ids == [2, 3]
    assert passage.downstream_node_id == 2
    assert passage.upstream_node_id == 3

    dam = next(event for event in model.events if event.osm_id == 500)
    assert dam.kind == "dam"
    assert dam.match_method == "waterbody_boundary"
    assert dam.matched_node_ids == [10, 11]
    assert dam.km == passage.downstream_km
    assert dam.boundary_object_type == "way"
    assert dam.boundary_osm_id == 600


def test_reservoir_closing_dam_shares_its_downstream_boundary(tmp_path):
    data = json.loads(_linear_feature_fixture(tmp_path).read_text(encoding="utf-8"))
    data["elements"].extend(
        [
            {"type": "node", "id": 32, "lon": 9.99, "lat": 50.005},
            {"type": "node", "id": 33, "lon": 10.01, "lat": 50.005},
            {
                "type": "way",
                "id": 501,
                "nodes": [1, 32, 2, 33, 1],
                "tags": {"waterway": "dam", "name": "Abschlussdamm"},
            },
        ]
    )
    fixture = tmp_path / "reservoir-closing-dam.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")

    passage = next(item for item in model.passages if item.osm_id == 600)
    dam = next(event for event in model.events if event.osm_id == 501)
    assert passage.downstream_node_id == 2
    assert 2 in dam.matched_node_ids
    assert dam.km == passage.downstream_km
    assert dam.match_method == "passage_downstream_boundary"
    assert dam.boundary_object_type == "way"
    assert dam.boundary_osm_id == 600

    output = tmp_path / "reservoir-closing-dam.svg"
    render_svg(model, output, debug=True)
    svg = output.read_text(encoding="utf-8")
    assert "Unterer Rand des durchflossenen Gewässers" in svg
    assert 'href="https://www.openstreetmap.org/way/600"' in svg


def test_linear_rapids_are_a_passage_not_a_graph_edge(tmp_path):
    data = json.loads(_linear_feature_fixture(tmp_path).read_text(encoding="utf-8"))
    data["elements"] = [
        element
        for element in data["elements"]
        if not (element["type"] == "way" and element["id"] in {500, 600})
    ]
    data["elements"].append(
        {
            "type": "way",
            "id": 700,
            "nodes": [6, 2],
            "tags": {"waterway": "rapids", "name": "Wilde Strecke"},
        }
    )
    fixture = tmp_path / "rapids.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert all(
        700 not in edge_data["way_ids"]
        for _a, _b, edge_data in result.graph.edges(data=True)
    )
    assert all(branch.way_id != 700 for branch in model.branches)
    rapids = next(item for item in model.passages if item.osm_id == 700)
    assert rapids.kind == "rapids"
    assert rapids.label == "Wilde Strecke"


def test_nested_passages_use_narrower_inner_shape(tmp_path):
    model = RiverModel(
        wikidata_id="QNESTED",
        name="Verschachtelter Testfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        passages=[
            RiverPassage(
                object_type="relation",
                osm_id=800,
                kind="reservoir",
                label="Außenspeicher",
                downstream_node_id=10,
                upstream_node_id=13,
                downstream_km=20,
                upstream_km=80,
            ),
            RiverPassage(
                object_type="way",
                osm_id=801,
                kind="pond",
                label="Innenteich",
                downstream_node_id=11,
                upstream_node_id=12,
                downstream_km=30,
                upstream_km=70,
            ),
        ],
    )
    output = tmp_path / "nested-passages.svg"
    render_svg(model, output)
    svg = output.read_text(encoding="utf-8")

    outer = svg.split('id="passage-relation-800"', 1)[1].split("</g>", 1)[0]
    inner = svg.split('id="passage-way-801"', 1)[1].split("</g>", 1)[0]
    assert 'data-osm-relation-id="800"' in outer
    assert 'data-osm-way-id="801"' in inner
    assert 'passage-depth-0' in outer
    assert 'width="74.00"' in outer
    assert 'passage-depth-1' in inner
    assert 'width="60.00"' in inner


def _source_formation_data(first_headwater_name="Kleine Oker"):
    return {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.010},
            {"type": "node", "id": 3, "lon": 9.99, "lat": 50.020},
            {"type": "node", "id": 4, "lon": 10.01, "lat": 50.020},
            {
                "type": "way",
                "id": 100,
                "nodes": [2, 1],
                "tags": {"waterway": "river", "name": "Oker"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [3, 2],
                "tags": {"waterway": "stream", "name": first_headwater_name},
            },
            {
                "type": "way",
                "id": 300,
                "nodes": [4, 2],
                "tags": {"waterway": "river", "name": "Große Oker"},
            },
            {
                "type": "relation",
                "id": 900,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "name": "Oker",
                    "wikidata": "QOKER",
                },
                "members": [{"type": "way", "ref": 100, "role": "main_stream"}],
            },
            {
                "type": "relation",
                "id": 901,
                "tags": {
                    "type": "waterway",
                    "waterway": "stream",
                    "name": first_headwater_name,
                    "wikidata": "QSMALL",
                    "destination": "Oker",
                },
                "members": [{"type": "way", "ref": 200, "role": "main_stream"}],
            },
            {
                "type": "relation",
                "id": 902,
                "tags": {
                    "type": "waterway",
                    "waterway": "river",
                    "name": "Große Oker",
                    "wikidata": "QBIG",
                    "destination": "Oker",
                },
                "members": [{"type": "way", "ref": 300, "role": "main_stream"}],
            },
        ]
    }


def test_named_headwaters_form_main_river_at_source(tmp_path):
    fixture = tmp_path / "source-formation.json"
    fixture.write_text(json.dumps(_source_formation_data()), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QOKER"), "QOKER")

    assert model.source_node_id == 2
    assert model.source_kind == "confluence"
    assert model.source_waterbody is None
    assert {branch.name for branch in model.source_branches} == {
        "Kleine Oker",
        "Große Oker",
    }
    assert {branch.relation_id for branch in model.source_branches} == {901, 902}
    assert {branch.wikidata_id for branch in model.source_branches} == {
        "QSMALL",
        "QBIG",
    }
    assert not model.branches
    assert next(event for event in model.events if event.node_id == 2).kind == "formation"

    output = tmp_path / "source-formation.svg"
    render_svg(model, output, debug=True, legend=True)
    svg = output.read_text(encoding="utf-8")
    assert 'id="source-formation"' in svg
    assert 'id="source-branch-path-way-200"' in svg
    assert 'id="source-branch-path-way-300"' in svg
    assert 'data-osm-way-id="200" data-osm-relation-id="901"' in svg
    assert 'data-osm-way-id="300" data-osm-relation-id="902"' in svg
    assert 'flow-indicator-source-branch' in svg
    assert "Kleine Oker" in svg and "Große Oker" in svg
    assert 'class="event-symbol event-formation' in svg
    assert 'href="https://www.openstreetmap.org/relation/901"' in svg
    assert 'href="https://www.openstreetmap.org/relation/902"' in svg
    assert svg.index('id="source-formation"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-2"')


def test_main_river_continuation_prevents_false_source_formation(tmp_path):
    data = _source_formation_data(first_headwater_name="Oker")
    first_relation = next(
        element
        for element in data["elements"]
        if element["type"] == "relation" and element["id"] == 901
    )
    first_relation["tags"]["wikidata"] = "QOKER"
    first_relation["members"][0]["role"] = "tributary"
    fixture = tmp_path / "source-continuation.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QOKER"), "QOKER")

    assert model.source_kind == "point"
    assert not model.source_branches
    assert next(event for event in model.events if event.node_id == 2).kind == "source"
    assert model.metadata["source_formation_rejected_reason"] == "target_continuation"

    messages = []
    output = tmp_path / "source-continuation.svg"
    process(
        "QOKER",
        dataset,
        tmp_path / "source-continuation-output.json",
        output,
        progress=messages.append,
        debug=True,
    )
    assert any(
        "keine Entstehung aus gleichrangigen Quellflüssen angenommen" in message
        for message in messages
    )
    assert "QA-Hinweis" not in output.read_text(encoding="utf-8")


def test_inflow_and_outflow_use_relation_name_when_direct_way_is_unnamed(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    tributary = next(
        element
        for element in data["elements"]
        if element["type"] == "way" and element["id"] == 200
    )
    tributary["tags"].pop("name")
    data["elements"].extend(
        [
            {"type": "node", "id": 6, "lon": 10.01, "lat": 50.01},
            {
                "type": "way",
                "id": 400,
                "nodes": [2, 6],
                "tags": {"waterway": "canal"},
            },
            {
                "type": "relation",
                "id": 901,
                "tags": {
                    "type": "waterway",
                    "waterway": "stream",
                    "name": "Relationsbach",
                    "wikidata": "QRELATIONSBACH",
                },
                "members": [{"type": "way", "ref": 200, "role": ""}],
            },
            {
                "type": "relation",
                "id": 902,
                "tags": {
                    "type": "waterway",
                    "waterway": "canal",
                    "name": "Relationskanal",
                    "wikidata": "QRELATIONSKANAL",
                },
                "members": [{"type": "way", "ref": 400, "role": ""}],
            },
        ]
    )
    fixture = tmp_path / "relation-named-tributary.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    branch = next(branch for branch in model.branches if branch.way_id == 200)

    assert branch.label == "Relationsbach"
    assert branch.relation_id == 901
    assert branch.wikidata_id == "QRELATIONSBACH"
    assert branch.name_source == "relation"
    assert branch.qa_flags == ["name_from_relation_missing_way_name"]
    outflow = next(branch for branch in model.branches if branch.way_id == 400)
    assert outflow.kind == "distributary"
    assert outflow.label == "Relationskanal"
    assert outflow.relation_id == 902
    assert outflow.wikidata_id == "QRELATIONSKANAL"
    assert outflow.name_source == "relation"
    assert outflow.qa_flags == ["name_from_relation_missing_way_name"]

    output = tmp_path / "relation-named-tributary.svg"
    messages = []
    process(
        "QTEST",
        dataset,
        tmp_path / "relation-named-tributary.json",
        output,
        progress=messages.append,
        debug=True,
    )
    svg = output.read_text()
    assert "Relationsbach" in svg
    assert "Relationskanal" in svg
    assert 'href="https://www.openstreetmap.org/relation/901"' in svg
    assert 'href="https://www.openstreetmap.org/relation/902"' in svg
    assert 'href="QRELATIONSBACH.svg"' in svg
    assert 'href="QRELATIONSKANAL.svg"' in svg
    assert "QA-Hinweis" not in svg
    assert any(
        "QA-Hinweis: Zufluss 'Relationsbach': OSM-Way 200 ohne name=*; "
        "Name aus OSM-Relation 901" in message
        for message in messages
    )
    assert any(
        "QA-Hinweis: Abfluss 'Relationskanal': OSM-Way 400 ohne name=*; "
        "Name aus OSM-Relation 902" in message
        for message in messages
    )


def test_direct_way_name_takes_precedence_over_relation_name(tmp_path):
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["elements"].append(
        {
            "type": "relation",
            "id": 901,
            "tags": {
                "type": "waterway",
                "waterway": "stream",
                "name": "Abweichender Relationsname",
            },
            "members": [{"type": "way", "ref": 200, "role": ""}],
        }
    )
    fixture = tmp_path / "way-and-relation-named-tributary.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")

    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    branch = next(branch for branch in model.branches if branch.way_id == 200)

    assert branch.label == "Testbach"
    assert branch.relation_id == 901
    assert branch.name_source == "way"
    assert not branch.qa_flags


def test_side_stream_has_two_main_connections():
    main_nodes = {1, 2, 3, 4}
    main_index = {1: 0, 2: 1, 3: 2, 4: 3}
    assert classify_branch([2, 10, 11, 4], main_nodes, main_index) == (
        "side_stream",
        2,
        4,
    )


def test_multiway_relation_is_one_side_stream():
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    result = build_graph(dataset, "QTEST")
    model = build_river_model(dataset, result, "QTEST")

    assert len(model.branches) == 1
    branch = model.branches[0]
    assert branch.kind == "side_stream"
    assert branch.label == "Mühlkanal"
    assert branch.way_ids == [201, 202, 203]
    assert branch.relation_id == 901
    assert branch.junction_node_id == 2
    assert branch.rejoin_node_id == 4
    assert branch.path_node_ids == [4, 11, 10, 2]
    assert branch.path_length_km > 1
    assert branch.connections == [
        {"node_id": 2, "km": branch.junction_km, "role": "inlet"},
        {"node_id": 4, "km": branch.rejoin_km, "role": "outlet"},
    ]
    assert not model.metadata["unresolved_side_stream_components"]
    dataset.merge_json(
        {
            "elements": [
                {"type": "node", "id": 20, "lon": 10.01, "lat": 50.001},
                {
                    "type": "way",
                    "id": 204,
                    "nodes": [20, 2],
                    "tags": {"waterway": "stream", "name": "Nur Zufluss"},
                },
                {
                    "type": "relation",
                    "id": 902,
                    "tags": {"type": "waterway", "waterway": "stream"},
                    "members": [{"type": "way", "ref": 204, "role": ""}],
                },
            ]
        }
    )
    assert side_stream_relation_ids(dataset, "QTEST") == [901]


def test_single_way_side_stream_has_directed_connections():
    connections = _directed_side_stream_connections(
        [30, 40, 20],
        {10, 20, 30},
        {20: 1_000, 30: 3_000},
    )
    assert connections == [
        {"node_id": 20, "km": 1.0, "role": "inlet"},
        {"node_id": 30, "km": 3.0, "role": "outlet"},
    ]


def test_reversed_connection_does_not_create_side_stream(tmp_path):
    data = {
        "elements": [
            {"type": "node", "id": 1, "lon": 10.0, "lat": 50.000},
            {"type": "node", "id": 2, "lon": 10.0, "lat": 50.001},
            {"type": "node", "id": 3, "lon": 10.0, "lat": 50.002},
            {"type": "node", "id": 10, "lon": 9.99, "lat": 50.001},
            {
                "type": "way",
                "id": 100,
                "nodes": [3, 2, 1],
                "tags": {"waterway": "river", "wikidata": "QREV"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [10, 2],
                "tags": {"waterway": "river", "name": "Sieber-Test"},
            },
            {
                "type": "way",
                "id": 201,
                "nodes": [10, 3],
                "tags": {"waterway": "ditch", "name": "Gegenrichtung"},
            },
        ]
    }
    fixture = tmp_path / "reverse.json"
    fixture.write_text(json.dumps(data), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QREV"), "QREV")
    assert all(branch.kind != "side_stream" for branch in model.branches)
    assert {branch.kind for branch in model.branches} == {"tributary"}


def test_directed_side_network_groups_multiple_inlets(tmp_path):
    elements = [
        {"type": "node", "id": node, "lon": 10.0, "lat": 50 + node / 1000}
        for node in (1, 2, 3, 4, 5)
    ]
    elements.extend(
        [
            {"type": "node", "id": 10, "lon": 9.99, "lat": 50.005},
            {"type": "node", "id": 11, "lon": 9.99, "lat": 50.003},
            {
                "type": "way",
                "id": 100,
                "nodes": [5, 4, 3, 2, 1],
                "tags": {"waterway": "river", "wikidata": "QNET"},
            },
            {
                "type": "way",
                "id": 200,
                "nodes": [5, 10, 11],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
            {
                "type": "way",
                "id": 201,
                "nodes": [11, 3],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
            {
                "type": "way",
                "id": 202,
                "nodes": [11, 2],
                "tags": {"waterway": "canal", "name": "Netzkanal"},
            },
        ]
    )
    fixture = tmp_path / "network.json"
    fixture.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    dataset = load_dataset_file(fixture)
    model = build_river_model(dataset, build_graph(dataset, "QNET"), "QNET")
    side_streams = [branch for branch in model.branches if branch.kind == "side_stream"]
    assert len(side_streams) == 1
    assert [(item["node_id"], item["role"]) for item in side_streams[0].connections] == [
        (2, "inlet"),
        (3, "inlet"),
        (5, "outlet"),
    ]


def test_label_positions_keep_minimum_gap_and_bounds():
    positions = _spread_label_positions(
        [("a", 100), ("b", 102), ("c", 104)],
        minimum_gap=18,
        low=90,
        high=150,
    )
    ordered = [positions[key] for key in ("a", "b", "c")]
    assert ordered[0] >= 90
    assert ordered[-1] <= 150
    assert ordered[1] - ordered[0] >= 18
    assert ordered[2] - ordered[1] >= 18


def test_global_label_layout_separates_branch_passage_and_event(tmp_path):
    model = RiverModel(
        wikidata_id="QLABELS",
        name="Beschriftungstest",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(10, 50, "weir", "Testwehr"),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Testbach",
                junction_node_id=10,
                junction_km=50,
                side="left",
            )
        ],
        passages=[
            RiverPassage(
                object_type="way",
                osm_id=600,
                kind="reservoir",
                label="Teststausee",
                downstream_node_id=11,
                upstream_node_id=12,
                downstream_km=49,
                upstream_km=51,
            )
        ],
    )
    output = tmp_path / "global-label-layout.svg"
    render_svg(model, output)
    root = ET.parse(output).getroot()

    branch_label = root.find(".//*[@id='branch-label-way-200']")
    passage_label = root.find(".//*[@id='passage-label-way-600']")
    event_label = root.find(".//*[@id='event-label-node-10']")
    assert branch_label is not None
    assert passage_label is not None
    assert event_label is not None

    # The branch keeps its mapped left side. Passage and event labels may use
    # either side, and every pair assigned to the same side is spread apart.
    assert branch_label.attrib["text-anchor"] == "end"
    assert passage_label.attrib["text-anchor"] == "start"
    labels = [branch_label, passage_label, event_label]
    for anchor in ("start", "end"):
        positions = sorted(
            float(label.attrib["y"])
            for label in labels
            if label.attrib["text-anchor"] == anchor
        )
        assert all(
            following - preceding >= 18
            for preceding, following in zip(positions, positions[1:])
        )

    svg = output.read_text(encoding="utf-8")
    assert 'class="passage passage-reservoir passage-depth-0 render-side-right"' in svg
    assert (
        'id="event-label-leader-node-10"' in svg
        or 'id="branch-label-leader-way-200"' in svg
    )


def test_waterway_links_support_direct_host_and_none_modes(tmp_path):
    model = RiverModel(
        wikidata_id="QMAIN",
        name="Hauptfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=10,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 10, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Nebenfluss",
                junction_node_id=10,
                junction_km=5,
                side="left",
                relation_id=300,
                wikidata_id="QBRANCH",
            )
        ],
    )

    direct_output = tmp_path / "direct.svg"
    render_svg(model, direct_output, waterway_link_mode="direct")
    direct = direct_output.read_text(encoding="utf-8")
    assert 'data-wikidata-id="QMAIN"' in direct
    assert 'data-wikidata-id="QBRANCH"' in direct
    assert 'data-osm-way-id="200"' in direct
    assert 'data-osm-relation-id="300"' in direct
    assert 'data-osm-node-id="1"' in direct
    assert 'data-osm-node-id="2"' in direct
    assert 'class="waterway-link waterway-link-direct"' in direct
    assert 'href="QBRANCH.svg"' in direct
    assert 'id="river-title"' in direct

    host_output = tmp_path / "host.svg"
    render_svg(
        model,
        host_output,
        embedded=True,
        waterway_link_mode="host",
    )
    host = host_output.read_text(encoding="utf-8")
    assert 'data-embedded="true"' in host
    assert 'class="waterway-link waterway-link-host"' in host
    assert 'role="link" tabindex="0"' in host
    assert 'data-svg-href="QBRANCH.svg"' in host
    assert '<a class="waterway-link waterway-link-host"' not in host
    assert 'id="river-title"' not in host
    assert '<title id="document-title">Hauptfluss</title>' in host

    none_output = tmp_path / "none.svg"
    render_svg(model, none_output, waterway_link_mode="none")
    unlinked = none_output.read_text(encoding="utf-8")
    assert 'data-waterway-link-mode="none"' in unlinked
    assert 'class="waterway-link' not in unlinked
    assert 'data-svg-href="QBRANCH.svg"' not in unlinked
    assert 'data-wikidata-id="QBRANCH"' in unlinked


def test_short_side_stream_uses_continuous_rounded_path(tmp_path):
    model = RiverModel(
        wikidata_id="QSHORT",
        name="Kurzer Testfluss",
        mouth_node_id=1,
        source_node_id=2,
        main_length_km=100,
        main_path=[1, 2],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=201,
                way_ids=[201, 202],
                kind="side_stream",
                label="Kurzer Kanal",
                junction_node_id=10,
                junction_km=50,
                rejoin_node_id=11,
                rejoin_km=51,
                side="left",
            )
        ],
    )
    output = tmp_path / "short-side-stream.svg"
    render_svg(model, output)
    svg = output.read_text()
    assert "branch-side-stream-short" in svg
    assert 'd="M 400 ' in svg
    assert " L 365 " in svg
    assert " C " not in svg
    assert ".branch-side-stream{stroke-linecap:round;stroke-linejoin:round}" in svg


def test_directed_side_stream_has_port_and_spine_chevrons(tmp_path):
    dataset = load_dataset_file(MULTIWAY_FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    output = tmp_path / "directed-side-stream.svg"
    render_svg(model, output)
    svg = output.read_text()

    assert 'id="flow-side-stream-way-201-port-0"' in svg
    assert 'id="flow-side-stream-way-201-port-1"' in svg
    assert 'flow-indicator-side-stream-inlet' in svg
    assert 'flow-indicator-side-stream-outlet' in svg
    assert 'id="flow-side-stream-way-201-spine"' in svg
    assert 'flow-indicator-side-stream-spine' in svg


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
    )
    render_svg(
        model,
        case_dir / "QTEST-embedded.svg",
        embedded=True,
        waterway_link_mode="host",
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
            "osm_relation_ids": [900],
            "geojson_schema_version": GEOJSON_SCHEMA_VERSION,
            "artifacts": {
                "svg": "testfluss/QTEST.svg",
                "embedded_svg": "testfluss/QTEST-embedded.svg",
                "river_json": "testfluss/river.json",
                "geojson": "testfluss/QTEST.geojson",
            },
        }
    ]


def test_manifest_rejects_mismatched_wikidata_id(tmp_path):
    case_dir = tmp_path / "testfluss"
    dataset = load_dataset_file(FIXTURE)
    model = process(
        "QTEST",
        dataset,
        case_dir / "river.json",
        case_dir / "QTEST.svg",
        geojson_path=case_dir / "QTEST.geojson",
    )
    render_svg(
        model,
        case_dir / "QTEST-embedded.svg",
        embedded=True,
        waterway_link_mode="host",
    )
    geojson = json.loads((case_dir / "QTEST.geojson").read_text(encoding="utf-8"))
    geojson["features"][0]["properties"]["wikidata_id"] = "QOTHER"
    (case_dir / "QTEST.geojson").write_text(
        json.dumps(geojson), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="QID stimmt"):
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
    assert catalogue["bbox"] == [10.0, 50.0, 10.0, 50.02]
    assert len(catalogue["features"]) == 1
    feature = catalogue["features"][0]
    assert feature["id"] == "waterway-QTEST"
    assert feature["bbox"] == [10.0, 50.0, 10.0, 50.02]
    assert feature["properties"] == {
        "feature_type": "waterway",
        "wikidata_id": "QTEST",
        "name": "Testfluss",
        "waterway_types": ["river"],
        "osm_relation_ids": [900],
        "geometry_complete": True,
        "diagram_available": True,
    }
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[10.0, 50.02], [10.0, 50.01], [10.0, 50.0]],
    }


def test_catalogue_keeps_partial_qid_waterway_visible():
    dataset = load_dataset_file(FIXTURE)
    del dataset.nodes[2]

    catalogue = build_catalogue(dataset, set())

    feature = catalogue["features"][0]
    assert feature["properties"]["geometry_complete"] is False
    assert feature["properties"]["diagram_available"] is False
    assert feature["geometry"] is None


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


def test_process_outputs(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    json_output = tmp_path / "river.json"
    svg_output = tmp_path / "river.svg"
    process("QTEST", dataset, json_output, svg_output)

    data = json.loads(json_output.read_text())
    assert data["wikidata_id"] == "QTEST"
    assert data["mouth_receiver"]["name"] == "Testarm"

    svg = svg_output.read_text()
    assert '<svg id="riverfahrplan"' in svg
    assert '<title id="document-title">Testfluss</title>' in svg
    assert 'viewBox="0 0 800 ' in svg
    assert 'id="legend"' not in svg
    assert '<text id="river-title" class="title" x="400" y="48" text-anchor="middle">' in svg
    assert "Testbach —" in svg
    assert "Testwehr" in svg
    assert "Wehr: Testwehr" not in svg
    assert "Flusskilometer entlang" not in svg
    assert "flow-marker" not in svg
    assert "marker-end" not in svg
    assert "branch-tributary" in svg
    assert "event-weir" in svg
    assert "mouth-receiver-label" in svg
    assert "Testarm" in svg
    assert "Quelle / oberes Ende" not in svg

    # Branch water lines are rendered first, the main stem covers their ends,
    # and event symbols remain on top of both waterway layers.
    assert svg.index('id="branch-path-way-200"') < svg.index('id="main-stem"')
    assert svg.index('id="main-stem"') < svg.index('id="event-symbol-node-2"')
    assert 'd="M 325 ' in svg and ' L 400 ' in svg

    # The second color is clipped to the full waterway width. Its dash lengths
    # and both colors are editable in CSS, without a separate border stroke.
    assert '.river,.branch,.mouth-receiver-line{stroke:#1769aa;' in svg
    assert '.river{stroke-width:10}' in svg
    assert '.branch{stroke-width:5;' in svg
    assert '.mouth-receiver-line{stroke-width:8}' in svg
    assert '--water-area-fill-opacity:.5' in svg
    assert '--water-area-stroke-opacity:1' in svg
    assert '--water-area-stroke-width:1' in svg
    assert 'fill-opacity:var(--water-area-fill-opacity)' in svg
    assert 'stroke-width:var(--water-area-stroke-width)' in svg
    assert '.flow-chevron-band{fill:none;stroke:#8fd0ee;stroke-dasharray:4 16;' in svg
    assert 'id="flow-main-stem"' in svg
    assert 'class="flow-chevron-band flow-chevron-band-left"' in svg
    assert 'class="flow-chevron-band flow-chevron-band-right"' in svg
    assert 'flow-chevron-shape' not in svg
    assert 'flow-chevron-down' not in svg
    assert 'id="flow-branch-way-200"' in svg
    # Testbach is a left-side tributary, therefore it flows right toward the stem.
    assert 'id="flow-branch-way-200" class="flow-indicator flow-indicator-horizontal flow-right' in svg
    assert 'id="flow-mouth-receiver" class="flow-indicator flow-indicator-horizontal flow-right' in svg
    assert 'class="flow-chevron-band flow-chevron-band-top"' in svg
    assert 'class="flow-chevron-band flow-chevron-band-bottom"' in svg
    assert '.flow-indicator-main-stem{display:none}' in svg

    # Event group classes must not reuse symbol classes, otherwise SVG stroke
    # properties leak into text and make labels look artificially bold.
    assert 'class="event event-object event-object-weir"' in svg
    assert 'class="event event-weir"' not in svg
    assert "text{font-family:sans-serif;fill:#111;font-weight:normal;stroke:none}" in svg

    # The mouth kilometre label is centered below the endpoint symbol, followed
    # by the receiving-waterway name.
    assert 'class="event-label event-label-mouth"' in svg
    assert 'text-anchor="middle">0.0 km</text>' in svg

    assert "https://www.openstreetmap.org/way/200" not in svg
    assert "https://www.openstreetmap.org/node/2" not in svg


def test_default_and_custom_stylesheets_are_embedded(tmp_path):
    assert DEFAULT_STYLESHEET.is_file()
    assert ".flow-chevron-band" in DEFAULT_STYLESHEET.read_text(encoding="utf-8")

    custom = tmp_path / "custom.css"
    custom.write_text(".river{stroke:#123456}\n", encoding="utf-8")
    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "custom-style.svg"
    process(
        "QTEST",
        dataset,
        tmp_path / "custom-style.json",
        output,
        stylesheet_path=custom,
    )
    svg = output.read_text()
    assert "<style>\n.river{stroke:#123456}\n\n</style>" in svg
    assert ".flow-chevron-band" not in svg


def test_external_stylesheet_is_referenced_instead_of_embedded(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    output = tmp_path / "referenced-style.svg"
    reference = "https://example.org/river.css?theme=blue&width=compact"
    process(
        "QTEST",
        dataset,
        tmp_path / "referenced-style.json",
        output,
        stylesheet_reference=reference,
    )
    svg = output.read_text()
    assert (
        '<?xml-stylesheet type="text/css" '
        'href="https://example.org/river.css?theme=blue&amp;width=compact"?>'
    ) in svg
    assert "<style>" not in svg


def test_renderer_rejects_two_stylesheet_modes(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    with pytest.raises(ValueError, match="schließen sich gegenseitig aus"):
        render_svg(
            model,
            tmp_path / "invalid.svg",
            stylesheet_path=tmp_path / "custom.css",
            stylesheet_reference="river.css",
        )


def test_wide_layout_preset_preserves_original_dimensions(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    output = tmp_path / "wide.svg"
    render_svg(model, output, layout_preset="wide")
    svg = output.read_text()

    assert 'viewBox="0 0 1500 ' in svg
    assert '<text id="river-title" class="title" x="750"' in svg
    assert 'd="M 600 ' in svg and ' L 750 ' in svg


def test_uniform_vertical_scale_is_default_and_proportional_remains_available(tmp_path):
    model = RiverModel(
        wikidata_id="QSCALE",
        name="Skalierungstest",
        mouth_node_id=1,
        source_node_id=4,
        main_length_km=100,
        main_path=[1, 2, 3, 4],
        events=[
            RiverEvent(1, 0, "mouth", ""),
            RiverEvent(2, 2, "weir", "Nahes Wehr"),
            RiverEvent(4, 100, "source", ""),
        ],
        branches=[
            RiverBranch(
                way_id=200,
                kind="tributary",
                label="Testbach",
                junction_node_id=3,
                junction_km=10,
                side="left",
            )
        ],
    )

    uniform_output = tmp_path / "uniform.svg"
    render_svg(model, uniform_output)
    uniform = uniform_output.read_text(encoding="utf-8")
    assert 'data-vertical-scale="uniform"' in uniform
    assert 'id="event-symbol-node-1" class="event-symbol event-mouth' in uniform
    assert 'cy="400.00"' in uniform
    assert 'id="event-symbol-node-2" class="event-symbol event-weir' in uniform
    assert 'x="390" y="296.00" width="20" height="8"' in uniform
    assert 'd="M 325 200.00 L 400 200.00"' in uniform
    assert 'id="event-symbol-node-4" class="event-symbol event-source' in uniform
    assert 'cy="100.00"' in uniform

    proportional_output = tmp_path / "proportional.svg"
    render_svg(model, proportional_output, vertical_scale="proportional")
    proportional = proportional_output.read_text(encoding="utf-8")
    assert 'data-vertical-scale="proportional"' in proportional
    assert 'cy="1000.00"' in proportional
    assert 'x="390" y="978.00" width="20" height="8"' in proportional
    assert 'd="M 325 910.00 L 400 910.00"' in proportional
    assert 'cy="100.00"' in proportional


def test_unknown_vertical_scale_is_rejected(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    model = build_river_model(dataset, build_graph(dataset, "QTEST"), "QTEST")
    with pytest.raises(ValueError, match="Unbekannte vertikale Skalierung"):
        render_svg(model, tmp_path / "invalid-scale.svg", vertical_scale="geographic")


def test_legend_is_opt_in(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    svg_output = tmp_path / "river-with-legend.svg"
    process(
        "QTEST",
        dataset,
        tmp_path / "river.json",
        svg_output,
        legend=True,
    )
    svg = svg_output.read_text()
    assert 'id="legend"' in svg
    assert "Legende" in svg


def test_debug_output_links_only_osm_ids(tmp_path):
    dataset = load_dataset_file(FIXTURE)
    svg_output = tmp_path / "debug.svg"
    process("QTEST", dataset, tmp_path / "river.json", svg_output, debug=True)
    svg = svg_output.read_text()

    assert "OSM way 200" in svg
    assert "OSM node 2" in svg
    assert "waterway=stream" in svg
    assert 'href="https://www.openstreetmap.org/way/200"' in svg
    assert 'href="https://www.openstreetmap.org/node/2"' in svg
    assert '<a class="debug-link debug-way-link"' in svg
    assert '<a class="debug-link debug-node-link"' in svg
    assert '<a href="https://www.openstreetmap.org/way/200"' not in svg

    # Compact labels contain only an info trigger. Full metadata lives in
    # pure-SVG :target cards above the drawing and remains individually linked.
    assert 'href="#debug-card-branch-way-200"' in svg
    assert 'id="debug-card-branch-way-200" class="debug-card"' in svg
    assert 'id="debug-card-event-node-1" class="debug-card"' in svg
    assert '.debug-card:target{display:inline;pointer-events:all}' in svg
    assert 'class="debug-card-close" href="#"' in svg
    assert 'id="debug-card-layer"' in svg
    branch_label = svg.split('id="branch-label-way-200"', 1)[1].split("</text>", 1)[0]
    assert "OSM way 200" not in branch_label
    assert "ⓘ" in branch_label
    assert "OSM node 1" in svg
    assert "OSM way 300" in svg


def test_load_dataset_file_reports_progress():
    messages = []
    dataset = load_dataset_file(FIXTURE, progress=messages.append)
    assert dataset.nodes
    assert any("OSM-Rohdaten:" in message for message in messages)
