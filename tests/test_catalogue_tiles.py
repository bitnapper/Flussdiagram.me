import json
import shutil
import subprocess

import pytest

from riverfahrplan.catalogue_tiles import write_web_catalogue
from riverfahrplan.pipeline import load_dataset_file, load_river_model_file
from riverfahrplan.regional import build_regional_site
from riverfahrplan.resources import default_web_dir
from riverfahrplan.svg_renderer import render_svg
from riverfahrplan.web_assets import prepare_web_site
from pathlib import Path


def test_crossing_line_is_clipped_and_deduplicable_across_tiles(tmp_path):
    catalogue = {
        "bbox": [-0.1, 0.1, 0.6, 0.1],
        "features": [{
            "type": "Feature", "id": "waterway-Q1",
            "properties": {"wikidata_id": "Q1", "name": "Grenzfluss", "diagram_available": True},
            "bbox": [-0.1, 0.1, 0.6, 0.1],
            "geometry": {"type": "LineString", "coordinates": [[-0.1, 0.1], [0.6, 0.1]]},
        }],
    }
    manifest = {"rivers": [{"wikidata_id": "Q1", "name": "Grenzfluss",
                            "osm_relation_ids": [10], "osm_way_ids": [20], "lawa_ids": ["42"]},
                           {"wikidata_id": None, "river_id": "R3", "name": "Stollen",
                            "osm_relation_ids": [3], "osm_way_ids": [], "lawa_ids": [],
                            "artifacts": {"svg": "stollen/R3.svg"}}]}
    path, count = write_web_catalogue(catalogue, manifest, tmp_path)
    index = json.loads(path.read_text())
    assert count == 4
    assert index["rivers"] == [["Q1", "Grenzfluss", [10], [20], ["42"]],
                               ["R3", "Stollen", [3], [], [], "stollen"]]
    assert [tile[:2] for tile in index["tiles"]] == [[-1, 0], [0, 0], [1, 0], [2, 0]]
    ids = set()
    for x, y, filename in index["tiles"]:
        tile = json.loads((tmp_path / "catalogue-tiles" / filename).read_text())
        assert len(tile["features"]) == 1
        feature = tile["features"][0]
        ids.add(feature["id"])
        assert x * 0.25 <= feature["bbox"][0] <= feature["bbox"][2] <= (x + 1) * 0.25
    assert ids == {"waterway-Q1"}


def test_rebuild_removes_obsolete_tiles(tmp_path):
    manifest = {"rivers": []}
    catalogue = {"bbox": [0, 0, 0.1, 0.1], "features": [{
        "type": "Feature", "id": "one", "properties": {}, "bbox": [0, 0, 0.1, 0.1],
        "geometry": {"type": "LineString", "coordinates": [[0, 0], [0.1, 0.1]]},
    }]}
    write_web_catalogue(catalogue, manifest, tmp_path)
    old_tile = next((tmp_path / "catalogue-tiles").glob("*.geojson"))
    assert len(list((tmp_path / "catalogue-tiles").glob("*.geojson"))) == 1
    catalogue["features"][0]["properties"]["name"] = "Neuer Name"
    write_web_catalogue(catalogue, manifest, tmp_path)
    new_name = json.loads((tmp_path / "web-index.json").read_text())["tiles"][0][2]
    new_tile = tmp_path / "catalogue-tiles" / new_name
    assert new_tile != old_tile
    assert old_tile.exists()  # clients with the preceding index may still request it
    write_web_catalogue({"bbox": None, "features": []}, manifest, tmp_path)
    assert new_tile.exists()
    write_web_catalogue({"bbox": None, "features": []}, manifest, tmp_path)
    assert not list((tmp_path / "catalogue-tiles").glob("*.geojson"))


def test_site_only_update_migrates_old_svg_layout(tmp_path):
    dataset = load_dataset_file(Path(__file__).parent / "fixtures" / "simple_river.json")
    output = tmp_path / "dist"
    build_regional_site(dataset, output, default_web_dir(), wikidata_ids=["QTEST"])
    web_svg = output / "rivers" / "QTEST" / "QTEST.svg"
    legacy = web_svg.with_name("QTEST-embedded.svg")
    web_svg.replace(legacy)
    render_svg(load_river_model_file(web_svg.parent / "river.json"), web_svg)
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["rivers"][0]["artifacts"]["embedded_svg"] = "rivers/QTEST/QTEST-embedded.svg"
    manifest_path.write_text(json.dumps(manifest))
    (output / "web-index.json").unlink()

    prepare_web_site(default_web_dir(), output)

    assert b'data-embedded="true"' in web_svg.read_bytes()
    assert not legacy.exists()
    assert "embedded_svg" not in json.loads(manifest_path.read_text())["rivers"][0]["artifacts"]
    assert (output / "web-index.json").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js unavailable")
def test_web_index_resolves_direct_links_without_catalogue():
    module = Path(__file__).parents[1] / "src/riverfahrplan/resources/web/river-ids.js"
    program = """
const assert = require('node:assert/strict');
const ids = require(process.argv[1]);
const entries = ids.entriesFromWebIndex({ rivers: [
  ['Q1', 'Fluss', [10], [20], ['42']],
  ['R3', 'Stollen', [3], [], [], 'stollen'],
  ['W4', 'Graben', [], [4], []],
  ['Q5', 'See', [], [5], [], 'waterbodies/Q5', 'waterbody', ['Q1'], true],
  ['W6', 'Alter See', [], [6], [], 'waterbodies/W6', 'waterbody', ['Q1']]
] });
assert.equal(ids.resolveHash('#wikidata=Q1', entries).qid, 'Q1');
assert.equal(ids.resolveHash('#osm=relation/3', entries).qid, 'R3');
assert.equal(ids.resolveHash('#osm=way/4', entries).qid, 'W4');
assert.equal(ids.resolveHash('#lawa=42', entries).qid, 'Q1');
assert.equal(entries[1].artifacts.svg, 'stollen/R3.svg');
assert.equal(entries[3].artifacts.svg, 'waterbodies/Q5/Q5.svg');
assert.equal(entries[3].artifacts.river_json, 'waterbodies/Q5/waterbody.json');
assert.equal(entries[3].diagram_available, true);
assert.equal(ids.resolveHash('#wikidata=Q5', entries).qid, 'Q5');
assert.equal(entries[4].artifacts.svg, undefined);
assert.equal(entries[4].detail_available, true);
assert.equal(ids.resolveHash('#osm=way/6', entries).qid, 'W6');
"""
    subprocess.run(["node", "-e", program, str(module)], check=True)
