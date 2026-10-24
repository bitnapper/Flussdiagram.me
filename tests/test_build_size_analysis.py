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
