import argparse
import json
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading
import pytest
from native_test_api import build_graph
from native_test_api import build_river_model
from flussdiagramme.osm import OsmDataset, OsmNode, OsmWay, OsmRelation
from native_test_api import process
from flussdiagramme.pbf import (
    OSMIUM_FILTER_EXPRESSIONS,
    REGIONAL_FILTER_EXPRESSIONS,
    load_pbf_dataset,
    osmium_filter_command,
)
from flussdiagramme.query_loader import QueryLoader
from native_test_api import collect_osm_qa_findings
from flussdiagramme.resources import default_query_dir, default_web_dir
from native_test_api import render_svg
FIXTURE = Path(__file__).parent / "fixtures" / "simple_river.json"
QUERY_DIR = default_query_dir()
WEB_DIR = default_web_dir()
REGIONAL_SITE_SCRIPT = (
    Path(__file__).parents[1] / "scripts" / "build-regional-site.sh"
)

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
    assert "n/man_made=mineshaft" in command
    assert "n/waterway=waterfall" in command
    assert "n/barrier=weir" in command
    assert "n/natural=spring" in command
    assert "n/ford" in command
    assert "wr/natural=water" in command
    assert "w/barrier=weir,dam" in command
    assert "r/barrier=weir,dam" in command

def test_regional_site_script_builds_deployable_directory():
    subprocess.run(["bash", "-n", REGIONAL_SITE_SCRIPT], check=True)
    script = REGIONAL_SITE_SCRIPT.read_text(encoding="utf-8")
    assert '--pbf-input "$pbf_input"' in script
    assert "--pbf-input OTHER.osm.pbf" in script
    assert '--manifest "$output_dir/manifest.json"' in script
    assert '--output "$output_dir/catalogue.geojson"' in script
    assert "web_runner=" in script
    assert '"${web_runner[@]}" "$output_dir"' in script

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
    assert 'node.main_nodes["man_made"="mineshaft"]' in query
    assert 'node(r.river_relations)["man_made"="mineshaft"]' in query
    assert 'node.main_nodes["waterway"="waterfall"]' in query
    assert 'node.main_nodes["barrier"="weir"]' in query
    assert 'node.main_nodes["ford"]' in query
    assert 'node.main_nodes["name"]' in query
    assert 'node(r.river_relations)["waterway"="waterfall"]' not in query
    assert "mineshaft_type" not in query
    assert ".containing_waters;" in query
    assert ".water_boundary_features;" in query
    assert "(._;>;);\nout body;" in query

def test_side_stream_relation_query_is_targeted():
    query = QueryLoader(QUERY_DIR).render(
        "side_stream_relations.overpass",
        RELATION_IDS="901,902",
    )
    assert "relation(id:901,902)" in query
    assert "relation(id:0)->.transfer_candidates" in query
    assert "way(r.selected)" in query
    assert "way(bn.transfer_nodes)" in query
