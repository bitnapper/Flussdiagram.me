import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from riverfahrplan.resources import default_web_dir
from riverfahrplan.web_assets import build_seo_files, copy_web_assets


def test_generated_river_pages_are_crawlable_and_escape_names(tmp_path):
    versions = copy_web_assets(default_web_dir(), tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({
        "rivers": [
            {"wikidata_id": "Q123", "name": "Aue & Bach", "length_km": 12.345},
            {"wikidata_id": "Q456", "name": "Zufluss", "length_km": None},
        ]
    }), encoding="utf-8")

    assert build_seo_files(tmp_path, versions, "https://example.test/water/") == 2
    page = (tmp_path / "rivers/Q123.html").read_text(encoding="utf-8")
    assert "Aue &amp; Bach" in page
    assert 'href="https://example.test/water/#wikidata=Q123"' in page
    assert 'href="https://example.test/water/rivers/Q123.html"' in page
    assert 'href="../app.css?v=' in page
    root = ET.parse(tmp_path / "sitemap.xml").getroot()
    urls = [element.text for element in root.iter() if element.tag.endswith("loc")]
    assert "https://example.test/water/rivers/Q123.html" in urls
    assert "Sitemap: https://example.test/water/sitemap.xml" in (
        tmp_path / "robots.txt"
    ).read_text(encoding="utf-8")

    (tmp_path / "manifest.json").write_text(
        '{"rivers":[{"wikidata_id":"Q456","name":"Zufluss"}]}', encoding="utf-8"
    )
    build_seo_files(tmp_path, versions, "https://example.test/water/")
    assert not (tmp_path / "rivers/Q123.html").exists()


def test_seo_rejects_invalid_site_url_and_manifest_identifier(tmp_path):
    versions = copy_web_assets(default_web_dir(), tmp_path)
    (tmp_path / "manifest.json").write_text(
        '{"rivers":[{"wikidata_id":"../unsafe","name":"X"}]}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="absolute HTTP"):
        build_seo_files(tmp_path, versions, "../relative")
    with pytest.raises(ValueError, match="Invalid Wikidata ID"):
        build_seo_files(tmp_path, versions)
