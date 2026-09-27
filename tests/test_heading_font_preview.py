from riverfahrplan.resources import default_web_dir
from riverfahrplan.web_assets import copy_web_assets


def test_optional_heading_fonts_are_local_and_content_versioned(tmp_path):
    source = default_web_dir()
    versions = copy_web_assets(source, tmp_path)
    css = (tmp_path / "app.css").read_text(encoding="utf-8")
    app = (tmp_path / "app.js").read_text(encoding="utf-8")

    for name in ("LibertinusSerif-Regular.ttf", "LibertinusSerif-Bold.ttf"):
        asset = f"fonts/{name}"
        assert (tmp_path / asset).read_bytes() == (source / asset).read_bytes()
        assert f'{asset}?v={versions[asset]}' in css

    assert (tmp_path / "fonts/LIBERTINUS-OFL.txt").is_file()
    assert '"font-preview-libertinus"' in app
    assert 'get("heading-font") === "libertinus"' in app
    assert 'html.font-preview-libertinus h1' in css
