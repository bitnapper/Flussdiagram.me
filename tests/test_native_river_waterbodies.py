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
