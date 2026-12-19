from pathlib import Path
from xml.etree import ElementTree

from flussdiagramme.resources import default_web_dir
from flussdiagramme.web_assets import copy_web_assets


WEB_DIR = default_web_dir()
PAGES = ("index.html", "impressum.html", "datenschutz.html")
FAVICON_LINK = (
    '<link rel="icon" type="image/svg+xml" sizes="any" href="favicon.svg">'
)


def test_static_pages_use_the_flowchart_favicon():
    favicon = WEB_DIR / "favicon.svg"

    assert favicon.is_file()
    root = ElementTree.parse(favicon).getroot()
    assert root.attrib["viewBox"] == "0 0 64 64"
    assert root.find("{http://www.w3.org/2000/svg}desc") is not None

    for page in PAGES:
        html = (WEB_DIR / page).read_text(encoding="utf-8")
        assert FAVICON_LINK in html


def test_web_asset_copy_versions_and_copies_favicon(tmp_path: Path):
    versions = copy_web_assets(WEB_DIR, tmp_path)
    version = versions["favicon.svg"]

    assert (tmp_path / "favicon.svg").read_bytes() == (
        WEB_DIR / "favicon.svg"
    ).read_bytes()
    for page in PAGES:
        html = (tmp_path / page).read_text(encoding="utf-8")
        assert f'href="favicon.svg?v={version}"' in html
