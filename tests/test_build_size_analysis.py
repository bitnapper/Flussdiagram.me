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
