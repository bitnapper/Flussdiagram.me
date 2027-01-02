"""Direct standing-water snapshots match the existing Python publisher."""
import hashlib
import json
import os
import shutil
import pytest
from flussdiagramme import connected_waterbodies as water
from flussdiagramme.osm import OsmRelation
from flussdiagramme.pbf import load_pbf_dataset
from flussdiagramme.worker_session import RustWorkerSession
from test_connected_waterbodies_rust import data, CASES
from test_native_river_build import worker, osmium, pbf_fixtures, execute, checked
STATE='.native-waterbodies-state.json'

def checked_water(process,root,exit_code=0):
    assert process.returncode==exit_code,process.stderr
    report=json.loads(process.stdout)
    assert report==json.loads((root/'build-report.json').read_text()) and report['completed']
    assert all(v==0 for v in report['retained_after'].values())
    assert report['waterbodies']['enabled']
    for ack in report['waterbodies']['files']:
        b=(root/ack['path']).read_bytes();assert len(b)==ack['bytes']
        assert hashlib.sha256(b).hexdigest()==ack['sha256']
    assert {p.name for p in root.iterdir() if p.name != '.native-noop-state.json'}=={'rivers','waterbodies','build-report.json','.native-build.json','.native-build.lock'}
    return report

def snapshot(root):
    return {str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file() and p.name!=STATE}


def test_native_grouped_polygons_preserve_parts_and_merge_connections(worker, osmium, tmp_path):
    import subprocess
    import sys
    from pathlib import Path

    dataset, _ = data("grouped")
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    output = tmp_path / "build"
    subprocess.run(
        [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
         "--pbf-input", source, "--river-id", "Q1", "--waterbodies", "--output", output],
        check=True, capture_output=True, text=True, timeout=120,
    )
    lake = output / "waterbodies" / "Q2"
    model = json.loads((lake / "waterbody.json").read_text())
    assert [obj["osm_id"] for obj in model["metadata"]["osm_objects"]] == [20, 40]
    assert [river["river_id"] for river in model["connections"]] == ["Q1"]
    geometry = json.loads((lake / "Q2.geojson").read_text())["features"][0]["geometry"]
    assert geometry["type"] == "MultiPolygon"
    assert len(geometry["coordinates"]) == 2


def test_website_shares_css_and_preserves_svg_hardlinks(worker, osmium, tmp_path):
    import re
    import subprocess
    import sys
    from pathlib import Path
    from xml.etree import ElementTree
    from flussdiagramme.admin_console import standalone_svg
    from flussdiagramme.resources import default_web_dir

    dataset, _ = data("grouped")
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    root = tmp_path / 'build'
    site = root / 'site'
    args = [worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
            '--pbf-input', source, '--river-id', 'Q1', '--waterbodies', '--output', root,
            '--website', '--web-assets', default_web_dir(), '--incremental']
    for attempt in range(4):
        build = subprocess.run(args, capture_output=True, text=True, timeout=120)
        assert build.returncode == 0, build.stderr
        state = json.loads((root / 'rivers/Q1/.native-build-state.json').read_text())
        assert not {'phase_seconds', 'parallel'}.intersection(state['row'])
        report = json.loads((root / 'build-report.json').read_text())
        if attempt == 0:
            assert report['rivers'][0]['phase_seconds']
            page = site / 'rivers/Q1.html'
            saved = tmp_path / 'original.html'
            saved.hardlink_to(page)
            stamp = page.stat().st_mtime_ns
        else:
            assert page.samefile(saved) and page.stat().st_mtime_ns == stamp
        styles = set()
        for folder, ident, working in [('rivers', 'Q1', 'river.svg'), ('waterbodies', 'Q2', 'Q2.svg')]:
            svg = site / folder / ident / f'{ident}.svg'
            assert svg.samefile(root / folder / ident / working)
            text = svg.read_text()
            assert '<style>' not in text and '<!--diagram-style-->' in text
            href = re.search(r'xml-stylesheet type="text/css" href="([^"]+)"', text)[1]
            css = (svg.parent / href).resolve()
            assert css.parent == site and css.samefile(root / css.name)
            styles.add(css)
            restored = standalone_svg(site, svg)
            assert b'<style>' in restored and b'xml-stylesheet' not in restored
            ElementTree.fromstring(restored)
        assert styles == set(site.glob('diagram-*.css')) and len(styles) == 2
        if attempt == 1:
            css.unlink()
        if attempt == 2:
            (root / css.name).unlink()


def test_incremental_retry_after_catalogue_limit_reuses_river(worker, osmium, tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    from flussdiagramme.osm import OsmNode, OsmWay
    from flussdiagramme.resources import default_web_dir

    dataset, _ = data("grouped")
    # Q3 is in the catalogue, but only Q1 has a successful river checkpoint.
    dataset.nodes[101] = OsmNode(101, 10.05, 51)
    dataset.nodes[102] = OsmNode(102, 10.06, 51)
    dataset.ways[101] = OsmWay(101, [101, 102], {
        "waterway": "stream", "name": "Bach 3", "wikidata": "Q3",
    })
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / 'scripts/create-native-runtime-config.py'
    subprocess.run([sys.executable, script, config], check=True)
    assets = tmp_path / 'assets'
    shutil.copytree(default_web_dir(), assets)
    large = assets / 'large.txt'
    large.write_bytes(b'x' * (2 * 1024**2 + 1))
    root = tmp_path / 'build'
    args = [worker, '--native-build', '--runtime-config', config, '--osmium-command', osmium,
            '--pbf-input', source, '--river-id', 'Q1', '--waterbodies', '--output', root,
            '--website', '--web-assets', assets, '--publication-limit-mib', '32']
    failed = subprocess.run([*args, '--file-limit-mib', '2'], capture_output=True, text=True, timeout=120)
    assert failed.returncode == 1
    assert 'native build output byte limit exceeded' in failed.stderr
    assert 'large.txt' in failed.stderr and '2097153 bytes, limit 2097152 bytes' in failed.stderr
    assert json.loads((root / 'build-report.json').read_text())['finalization_pending']
    retry = subprocess.run([*args, '--incremental', '--file-limit-mib', '4'],
                           capture_output=True, text=True, timeout=120)
    assert retry.returncode == 0, retry.stderr
    report = json.loads((root / 'build-report.json').read_text())
    assert report['completed'] and report['cache']['reused'] == 1
    assert report['cache']['rebuilt'] == 0
    assert report['publication']['rivers'] == 1
    catalogue = json.loads((root / 'site/catalogue.geojson').read_text())
    rivers = [f['properties'] for f in catalogue['features']
              if f['properties']['feature_type'] == 'waterway']
    assert {r['wikidata_id']: r['diagram_available'] for r in rivers} == {'Q1': True, 'Q3': False}


@pytest.mark.parametrize("case", ["outline", "flow", "no_lake"])
def test_catalogue_only_merges_published_lake_outlines(worker, osmium, tmp_path, case):
    import subprocess
    import sys
    from pathlib import Path
    from flussdiagramme.osm import OsmWay
    from flussdiagramme.resources import default_web_dir

    dataset, _ = data("relation")
    dataset.ways[20].tags = {}
    dataset.relations[30].tags.update(waterway="yes", wikidata="Q2")
    if case == "flow":
        dataset.ways[40] = OsmWay(40, [1, 3], {"waterway": "stream", "wikidata": "Q2"})
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    root = tmp_path / "build"
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    args = [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
            "--pbf-input", source, "--output", root, "--website", "--web-assets", default_web_dir()]
    args.extend(["--river-id", "Q1"] if case == "flow" else ["--all-rivers"])
    if case != "no_lake":
        args.append("--waterbodies")
    run = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    site = root / "site"
    features = json.loads((site / "catalogue.geojson").read_text())["features"]
    matches = [f["properties"] for f in features if 30 in f["properties"]["osm_relation_ids"]]
    expected = {"outline": ["waterbody"], "flow": ["waterbody", "waterway"], "no_lake": ["waterway"]}
    assert sorted(p["feature_type"] for p in matches) == expected[case]
    if case == "outline":
        assert matches[0]["osm_way_ids"] == [20]
        assert matches[0]["diagram_available"]
        report = json.loads((root / "build-report.json").read_text())
        assert any(f["code"] == "skipped_standing_water" and f["object_type"] == "relation"
                   and f["osm_id"] == 30 for f in report["structural_qa"]["findings"])
        manifest = json.loads((site / "manifest.json").read_text())
        assert [r["entity_kind"] for r in manifest["rivers"] if r["wikidata_id"] == "Q2"] == ["waterbody"]
        index = json.loads((site / "web-index.json").read_text())
        assert [(r[2], r[6]) for r in index["rivers"] if r[0] == "Q2"] == [([30], "waterbody")]
        tiles = [json.loads((site / "catalogue-tiles" / name).read_text())
                 for _, _, name in index["tiles"]]
        lake = [f["properties"] for tile in tiles for f in tile["features"]
                if f["properties"]["wikidata_id"] == "Q2"]
        assert lake and all(p["entity_kind"] == "waterbody" and p["osm_relation_ids"] == [30]
                            for p in lake)


@pytest.mark.parametrize("case", ["same_way", "separate_objects"])
def test_waterbody_fallback_does_not_shadow_river(worker, osmium, tmp_path, case):
    import subprocess
    import sys
    from pathlib import Path
    from flussdiagramme.resources import default_web_dir
    from flussdiagramme.structural_qa_rust import decode

    dataset, _ = data("identity_collision")
    if case == "same_way":
        dataset.ways[20].tags = {"name": "Schloßgraben", "natural": "water", "waterway": "ditch"}
    source = pbf_fixtures.make_pbf(dataset.to_overpass_json(), tmp_path / "input.pbf", osmium)
    root = tmp_path / "build"
    config = tmp_path / "runtime.json"
    script = Path(__file__).resolve().parents[1] / "scripts/create-native-runtime-config.py"
    subprocess.run([sys.executable, script, config], check=True)
    args = [worker, "--native-build", "--runtime-config", config, "--osmium-command", osmium,
            "--pbf-input", source, "--output", root, "--website", "--web-assets", default_web_dir(),
            "--all-rivers", "--waterbodies", "--incremental"]
    run = subprocess.run(args, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    site = root / "site"
    report = json.loads((root / "build-report.json").read_text())
    findings = [f for f in decode(report["structural_qa"]) if f.code == "ambiguous_waterway_identity"]
    index = json.loads((site / "web-index.json").read_text())
    assert sorted(row[0] for row in index["rivers"]) == ["Q1", "W20"]
    manifest = json.loads((site / "manifest.json").read_text())
    assert sorted(r.get("river_id") or r["wikidata_id"] for r in manifest["rivers"]) == ["Q1", "W20"]
    catalogue = json.loads((site / "catalogue.geojson").read_text())
    matches = [f["properties"] for f in catalogue["features"] if f["properties"].get("river_id") == "W20"]
    assert len(matches) == 1 and matches[0]["diagram_available"]
    if case == "same_way":
        assert matches[0]["feature_type"] == "waterway"
        model = json.loads((site / "rivers/W20/river.json").read_text())
        assert not model["passages"]
        way = next(obj for obj in model["metadata"]["osm_objects"]
                   if obj["object_type"] == "way" and obj["osm_id"] == 20)
        assert "main" in way["roles"] and "passage" not in way["roles"]
        assert not (site / "waterbodies/W20").exists()
        assert [(f.wikidata_id, f.object_type, f.osm_id) for f in findings] == [("W20", "way", 20)]
        assert findings[0].details["waterway"] == "ditch"
    else:
        assert matches[0]["feature_type"] == "waterbody"
        assert (site / "waterbodies/W20/waterbody.json").is_file()
        assert not findings


@pytest.mark.parametrize("relation", [False, True])
@pytest.mark.parametrize("kind", ["lake", "pond"])
def test_distinct_area_with_same_wikidata_remains_a_passage(worker, relation, kind):
    from test_water_area_classification_742 import area_dataset

    dataset = area_dataset(kind, relation)
    area = dataset.relations[200] if relation else dataset.ways[100]
    area.tags["wikidata"] = "Q1"
    with RustWorkerSession(worker) as session:
        session.import_dataset("source", dataset)
        session.dataset_model_start("source", "Q1", save_as="model")
        session.dataset_model_features("source", "model", save_as="model")
        passages = session.get("model", pointer="/passages")
    assert [(p["object_type"], p["osm_id"], p["kind"]) for p in passages] == [
        ("relation", 200, kind) if relation else ("way", 100, kind)
    ]


def test_flowing_multipolygon_does_not_create_passage_from_own_ring(worker):
    dataset, _ = data("relation")
    dataset.relations[30].tags.update(waterway="ditch", wikidata="Q2")
    dataset.ways[20].tags.update(waterway="ditch")
    with RustWorkerSession(worker) as session:
        session.import_dataset("source", dataset)
        session.dataset_model_start("source", "Q2", save_as="model")
        session.dataset_model_features("source", "model", save_as="model")
        assert session.get("model", pointer="/passages") == []
