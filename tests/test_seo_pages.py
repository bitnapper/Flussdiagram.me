import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from flussdiagramme.resources import default_web_dir
from flussdiagramme.web_assets import build_seo_files, copy_web_assets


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
    with pytest.raises(ValueError, match="Invalid river ID"):
        build_seo_files(tmp_path, versions)


def test_sitemap_splits_and_removes_only_its_own_obsolete_parts(tmp_path, monkeypatch):
    from flussdiagramme import web_assets
    monkeypatch.setattr(web_assets, "SITEMAP_MAX_URLS", 2)
    urls = [f"https://example.test/water/rivers/Q{i}.html" for i in range(5)]
    web_assets._write_sitemaps(tmp_path, urls, "https://example.test/water/")
    root = ET.parse(tmp_path / "sitemap.xml").getroot()
    assert root.tag.endswith("sitemapindex")
    parts = [element.text.rsplit("/", 1)[1] for element in root.iter()
             if element.tag.endswith("loc")]
    assert len(parts) == 3
    actual = []
    for part in parts:
        locations = [element.text for element in ET.parse(tmp_path / part).getroot().iter()
                     if element.tag.endswith("loc")]
        assert len(locations) <= 2
        actual.extend(locations)
    assert actual == urls
    custom = tmp_path / "sitemap-custom.xml"
    custom.write_text("user maintained")
    web_assets._write_sitemaps(tmp_path, urls[:1], "https://example.test/water/")
    assert ET.parse(tmp_path / "sitemap.xml").getroot().tag.endswith("urlset")
    assert not any((tmp_path / part).exists() for part in parts)
    assert custom.read_text() == "user maintained"


def test_sitemap_byte_limit_counts_utf8_and_xml_escaping(tmp_path, monkeypatch):
    from flussdiagramme import web_assets
    monkeypatch.setattr(web_assets, "SITEMAP_MAX_BYTES", 500)
    urls = [f"https://example.test/{'x' * 120}?a=ä&b={i}" for i in range(4)]
    web_assets._write_sitemaps(tmp_path, urls, "https://example.test/")
    root = ET.parse(tmp_path / "sitemap.xml").getroot()
    assert root.tag.endswith("sitemapindex")
    for part in tmp_path.glob("sitemap-*.xml"):
        assert part.stat().st_size <= 500
        ET.parse(part)


def test_shared_page_is_published_once_with_normalized_last_name(tmp_path):
    versions = copy_web_assets(default_web_dir(), tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps({"rivers": [
        {"river_id": "W53045699", "name": "Zufluss"},
        {"river_id": "W53045699", "name": "Mu\u0308hlbach"},
    ]}), encoding="utf-8")

    assert build_seo_files(tmp_path, versions) == 1
    assert "Mühlbach" in (tmp_path / "rivers/W53045699.html").read_text()
    for path in ("rivers.html", "sitemap.xml"):
        text = (tmp_path / path).read_text()
        assert text.count("rivers/W53045699.html") == 1
