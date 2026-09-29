"""Check artefact classification and startup transfer measurements."""

from pathlib import Path
import runpy


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze-build-size.py"


def test_size_analysis_keeps_embedded_svg_and_geojson_separate(tmp_path):
    module = runpy.run_path(str(SCRIPT))
    files = {
        "manifest.json": b'{}',
        "catalogue.geojson": b'{"features":[]}' * 10,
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
    assert result["categories"]["river embedded SVG"]["bytes"] == 75
    assert result["categories"]["river export SVG"]["bytes"] == 50
    assert result["largest_river_geojson"] == [
        {"path": "rivers/Q1/Q1.geojson", "bytes": 101}
    ]
    assert result["startup_files"]["catalogue.geojson"]["gzip_bytes"] < len(files["catalogue.geojson"])
