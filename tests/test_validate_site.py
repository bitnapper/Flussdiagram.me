import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def test_validate_uses_existing_site_and_propagates_errors(tmp_path):
    site = tmp_path / "test site"
    site.mkdir()
    checker = tmp_path / "vnu"
    checker.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 1\n')
    checker.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", VNU_JAR="")

    def validate():
        return subprocess.run(
            ["make", "validate", f"SITE={site}"], cwd=ROOT, env=env,
            text=True, capture_output=True,
        )

    for filename in ("index.html", "rivers.html", "web-index.json"):
        (site / filename).write_text("fixture")
    incomplete = validate()
    assert "manifest.json" in incomplete.stderr
    assert incomplete.returncode and "--skip-non-svg" not in incomplete.stdout
    (site / "manifest.json").write_text("{}")
    checked = validate()
    assert checked.returncode
    assert "--skip-non-css" in checked.stdout
    assert "--skip-non-svg" in checked.stdout
    assert checked.stdout.splitlines()[-1] == str(site.resolve())
