import runpy
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).parents[1]
GENERATOR = ROOT / "scripts" / "generate-manpages.py"


def test_manpages_match_cli_parsers_and_render_as_roff():
    generator = runpy.run_path(str(GENERATOR))
    pages = generator["PAGES"]
    assert len(pages) == 8
    for command, spec in pages.items():
        path = ROOT / "man" / f"{command}.1"
        assert path.read_text(encoding="utf-8") == generator["render_page"](command, spec)
        if shutil.which("groff"):
            subprocess.run(
                ["groff", "-Kutf8", "-man", "-Tutf8", "-z", str(path)],
                check=True, capture_output=True,
            )


def test_editable_manpages_are_linked_idempotently(tmp_path):
    installer = runpy.run_path(str(ROOT / "scripts" / "install-editable-manpages.py"))
    count, destination = installer["install"](tmp_path)
    assert count == 8
    assert (destination / "riverfahrplan-regional-build.1").resolve() == (
        ROOT / "man" / "riverfahrplan-regional-build.1"
    )
    assert installer["install"](tmp_path)[0] == 0
