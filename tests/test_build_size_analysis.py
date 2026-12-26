"""Check artefact classification and startup transfer measurements."""

from pathlib import Path
import runpy


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze-build-size.py"


def test_size_analysis_keeps_embedded_svg_and_geojson_separate(tmp_path):
    module = runpy.run_path(str(SCRIPT))
    files = {
        "manifest.json": b'{}',
        "catalogue.geojson": b'{"features":[]}' * 10,
        "web-index.json": b'{"rivers":[]}' * 10,
        "catalogue-tiles/1_2.geojson": b'{"features":[]}',
        "rivers/Q1/Q1.geojson": b"x" * 101,
        "rivers/Q1/Q1.svg": b"y" * 50,
        "rivers/Q1/Q1-embedded.svg": b"z" * 75,
        "rivers/Q1/river.json": b"r" * 25,
    }
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    result = module["analyse"](tmp_path, measure_gzip=True)
    assert result["total_bytes"] == sum(map(len, files.values()))
    assert result["categories"]["river GeoJSON"] == {"files": 1, "bytes": 101}
    assert result["categories"]["legacy embedded SVG"]["bytes"] == 75
    assert result["categories"]["river web SVG"]["bytes"] == 50
    assert result["largest_river_geojson"] == [
        {"path": "rivers/Q1/Q1.geojson", "bytes": 101}
    ]
    assert result["startup_files"]["web-index.json"]["gzip_bytes"] < len(files["web-index.json"])
    assert result["full_index_files"]["catalogue.geojson"] == len(files["catalogue.geojson"])
    assert result["categories"]["catalogue tiles"]["files"] == 1


def test_native_build_root_counts_only_public_snapshot(tmp_path):
    module = runpy.run_path(str(SCRIPT))
    (tmp_path/'site/rivers/Q1').mkdir(parents=True)
    (tmp_path/'site/rivers/Q1/Q1.geojson').write_bytes(b'public')
    (tmp_path/'site/web-index.json').write_bytes(b'{}')
    (tmp_path/'rivers/Q1').mkdir(parents=True)
    (tmp_path/'rivers/Q1/river.geojson').write_bytes(b'private duplicate')
    (tmp_path/'build-report.json').write_bytes(b'diagnostic')
    result = module['analyse'](tmp_path)
    assert result == module['analyse'](tmp_path/'site')
    assert result['total_bytes'] == 8 and result['file_count'] == 2
    assert result['categories']['river GeoJSON']['bytes'] == 6


def test_native_marker_without_site_does_not_measure_private_files(tmp_path):
    import pytest
    module = runpy.run_path(str(SCRIPT))
    (tmp_path/'.native-build.json').write_text('{}')
    with pytest.raises(ValueError, match='Build-Verzeichnis fehlt'):
        module['analyse'](tmp_path)


def test_disk_usage_counts_shared_files_once_and_skips_links(tmp_path):
    disk_usage = runpy.run_path(str(SCRIPT))['disk_usage']
    work = tmp_path / 'rivers/Q1/river.svg'
    work.parent.mkdir(parents=True)
    work.write_bytes(b'river' * 2000)
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'Q1.svg').hardlink_to(work)
    (site / 'alias.svg').hardlink_to(work)
    (site / 'loop').symlink_to(tmp_path, target_is_directory=True)
    (site / 'external').symlink_to(work)
    report = tmp_path / 'build-report.json'
    report.write_bytes(b'{}')
    state = work.with_name('.native-build-state.json')
    state.write_bytes(b'{}')
    result = disk_usage(tmp_path)
    allocated = sum(f.stat().st_blocks * 512 for f in (work, report, state))
    assert result['total'] == dict(paths=5, files=3, logical_bytes=30004,
                                   unique_bytes=10004, allocated_bytes=allocated)
    assert result['purposes']['Arbeitsdaten']['allocated_bytes'] == 0
    assert result['purposes']['Website']['unique_bytes'] == 10000
    assert result['purposes']['Berichte']['files'] == result['purposes']['Build-Zustand']['files'] == 1
    assert result['types']['.svg']['paths'] == 3
    assert result['skipped'] == result['hardlink_aliases'] == 2
    for grouping in ('types', 'purposes'):
        for field, value in result['total'].items():
            assert sum(item[field] for item in result[grouping].values()) == value


def test_make_size_config_and_override(tmp_path):
    import json
    import subprocess
    import sys

    root = tmp_path / 'D A CH'
    root.mkdir()
    config = tmp_path / 'config'
    config.write_text(f"BUILD_OUTPUT='{root}'\n")

    def measure(*options):
        output = subprocess.check_output(
            ['make', 'size', f'PYTHON={sys.executable}', f'CONFIG={config}', 'ARGS=--json', *options],
            cwd=SCRIPT.parents[1], text=True)
        return json.loads(output)

    assert measure()['total']['files'] == 0
    (root / 'web-index.json').write_bytes(b'{}')
    assert measure()['purposes']['Website']['files'] == 1
    assert measure(f'OUTPUT={tmp_path}')['total']['files'] == 2
