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


def test_details_partition_bundled_payload_and_count_repeated_values(tmp_path):
    import gzip
    import json
    import subprocess
    import sys

    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()

    tags = {'name': 'Mühlbach', 'waterway': 'stream'}
    coordinates = [[10.25, 51.1], [10.26, 51.2]]
    line = {'type': 'LineString', 'coordinates': coordinates}
    model = {
        'name': 'Mühlbach', 'main_path': [1, 2], 'branches': [], 'events': [{'kind': 'weir'}],
        'passages': [], 'metadata': {'osm_objects': [{'tags': tags, 'id': i} for i in range(3)],
                                    'qa_findings': [{'message': 'Prüfung'}]},
        'geojson': {'type': 'FeatureCollection', 'features': [
            {'geometry': line}, {'geometry': {'type': 'GeometryCollection', 'geometries': [line]}},
            {'geometry': None}]},
    }
    lake = {'diagram': {'ports': []}, 'connections': [], 'geojson': {'features': []}}
    site = tmp_path / 'site'
    river = site / 'rivers/Q1/river.json'
    body = site / 'waterbodies/Q2/waterbody.json'
    for path, data in ((river, model), (body, lake)):
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    (site / 'web-index.json').write_bytes(b'{}')
    (site / 'manifest.json').write_bytes(b'never parsed')
    (site / 'rivers/Q1/.native-build-state.json').write_bytes(b'never parsed')
    (tmp_path / 'rivers/Q1').mkdir(parents=True)
    (tmp_path / 'rivers/Q1/river.json').hardlink_to(river)
    (site / 'rivers/Q3').symlink_to(river.parent, target_is_directory=True)
    raw = [river.read_bytes(), body.read_bytes()]
    result = json.loads(subprocess.check_output(
        ['make', 'size', f'OUTPUT={tmp_path}', f'PYTHON={sys.executable}', 'ARGS=--details --json'],
        cwd=SCRIPT.parents[1]))
    report = result['details']
    assert report['files'] == {'rivers': 1, 'waterbodies': 1}
    assert report['raw_bytes'] == sum(map(len, raw))
    assert report['gzip_bytes'] == sum(len(gzip.compress(b, compresslevel=6, mtime=0)) for b in raw)
    assert sum(report['parts_bytes'].values()) == report['compact_bytes'] == len(compact(model)) + len(compact(lake))
    assert report['repeated_value_bytes'] == {'tags': 2 * len(compact(tags)), 'coordinates': len(compact(coordinates))}
    assert report['parts_bytes']['tags'] == 3 * len(b'"tags":' + compact(tags) + b',')
    assert report['parts_bytes']['coordinates'] == 2 * len(b'"coordinates":' + compact(coordinates) + b',')
    assert report == runpy.run_path(str(SCRIPT))['disk_usage'](site, details=True)['details']
    assert raw == [river.read_bytes(), body.read_bytes()]


def test_details_separate_files_exclude_tiles_and_working_tree(tmp_path, capsys):
    module = runpy.run_path(str(SCRIPT))
    folder = tmp_path / 'site/rivers/Q1'
    folder.mkdir(parents=True)
    (folder / 'river.json').write_bytes(b'{"metadata":null}')
    (folder / 'Q1.geojson').write_bytes(b'{"features":[{"geometry":{"coordinates":[1,2]}}]}')
    (tmp_path / 'site/catalogue-tiles').mkdir()
    (tmp_path / 'site/catalogue-tiles/0.geojson').write_bytes(b'not detail data')
    (tmp_path / 'rivers/Q1').mkdir(parents=True)
    (tmp_path / 'rivers/Q1/river.json').write_bytes(b'not detail data')
    module['main']([str(tmp_path), '--details'])
    text = capsys.readouterr().out
    assert 'Separate GeoJSON-Dateien: 1' in text and 'Koordinaten' in text and 'gzip' in text
    assert 'details' not in module['disk_usage'](tmp_path)


def test_details_error_identifies_file_and_default_skips_payload(tmp_path):
    import pytest
    module = runpy.run_path(str(SCRIPT))
    river = tmp_path / 'site/rivers/Q1/river.json'
    river.parent.mkdir(parents=True)
    river.write_bytes(b'{')
    assert module['disk_usage'](tmp_path)['total']['files'] == 1
    with pytest.raises(ValueError, match='Q1/river.json'):
        module['disk_usage'](tmp_path, details=True)


def test_details_measure_actual_gzip_bytes(tmp_path):
    import gzip
    module = runpy.run_path(str(SCRIPT))
    river = tmp_path / 'site/rivers/Q1/river.json.gz'
    river.parent.mkdir(parents=True)
    raw = b'{"events":[],"name":"' + b'a' * 2000 + b'"}'
    stored = gzip.compress(raw, compresslevel=1)
    river.write_bytes(stored)
    details = module['disk_usage'](tmp_path, details=True)['details']
    assert details['compressed_files'] == details['files']['rivers'] == 1
    assert details['stored_bytes'] == details['gzip_bytes'] == len(stored)
    assert details['raw_bytes'] == len(raw)


def test_upload_counts_paths_and_exclusions_in_site_only(tmp_path, capsys):
    module = runpy.run_path(str(SCRIPT))
    site = tmp_path / 'site'
    files = {
        'web-index.json': 10, 'rivers/manifest.json': 11,
        'rivers/Q1.html': 12, 'index.html': 13,
        'rivers/Q1/river.json.gz': 14, 'waterbodies/Q2/waterbody.json': 15,
        'rivers/Q1/Q1.svg': 16, 'rivers/Q1/Q1.geojson': 17,
        'catalogue-tiles/tile.geojson.gz': 18,
        'rivers/Q1/.render-state.json': 19, 'manifest.json': 20,
        'catalogue.geojson': 21, 'fonts/README.md': 22,
        '.render-state.json/hidden': 23,
    }
    for name, size in files.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'x' * size)
    (site / 'alias.html').hardlink_to(site / 'index.html')
    (tmp_path / 'private.json').write_bytes(b'local')
    (tmp_path / 'shared').hardlink_to(site / 'index.html')
    report = module['disk_usage'](tmp_path)
    assert report['upload'] == module['disk_usage'](site)['upload'] == {
        'details': {'files': 4, 'bytes': 62},
        'tiles': {'files': 1, 'bytes': 18},
        'html': {'files': 3, 'bytes': 38},
        'other': {'files': 2, 'bytes': 21},
        'total': {'files': 10, 'bytes': 139},
        'excluded': {'files': 5, 'bytes': 105},
    }
    module['print_disk'](report)
    output = capsys.readouterr().out
    assert 'Upload gesamt' in output and 'Vom Upload ausgeschlossen' in output


def test_incomplete_native_build_never_counts_private_files_as_upload(tmp_path):
    (tmp_path / '.native-build.json').write_text('{}')
    (tmp_path / 'web-index.json').write_text('{}')
    assert 'upload' not in runpy.run_path(str(SCRIPT))['disk_usage'](tmp_path)
