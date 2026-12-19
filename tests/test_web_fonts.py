from flussdiagramme.resources import default_web_dir
from flussdiagramme.web_assets import FONT_ASSETS, copy_web_assets


def test_active_web_fonts_are_local_and_content_versioned(tmp_path):
    source = default_web_dir()
    versions = copy_web_assets(source, tmp_path)
    css = (tmp_path / "app.css").read_text(encoding="utf-8")
    for asset in FONT_ASSETS:
        assert (tmp_path / asset).read_bytes() == (source / asset).read_bytes()
        assert f'{asset}?v={versions[asset]}' in css
    assert (tmp_path / "fonts/OFL.txt").is_file()
    assert (tmp_path / "fonts/Libertinus-OFL.txt").is_file()
    assert 'font-family: "Libertinus Serif"' in css
    assert not list((tmp_path / "fonts").glob("Libertinus*.ttf"))
    assert "font-preview-libertinus" not in css
