"""Public exports must leave the reusable build and its hard links intact."""
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src/flussdiagramme/resources/web/app.js"
export = runpy.run_path(str(ROOT / "scripts/compact-site.py"))["export"]


@pytest.fixture
def site(tmp_path):
    source = tmp_path / "site"
    source.mkdir()
    for name in ("web-index.json", "manifest.json", "catalogue.geojson",
                 ".native-publication-state.json", "index.html"):
        (source / name).write_text("{}")
    (source / "app.js").write_bytes(APP.read_bytes())
    for qid in ("Q1", "Q2"):
        folder = source / "rivers" / qid
        folder.mkdir(parents=True)
        (folder / "river.json").write_text('{"name":"Ö","main_path":[1,2],"events":[]}')
        (folder / f"{qid}.svg").write_text(
            '<?xml version="1.0"?>\n<svg><style>text{fill:red}</style><text>Ö</text></svg>')
        (folder / f"{qid}.geojson").write_text("{}")
    return source


@pytest.mark.parametrize("compressed", [False, True])
def test_export(site, tmp_path, compressed):
    output = tmp_path / "public"
    export(site, output, compressed)
    assert (output / "web-index.json").exists()
    for name in ("manifest.json", "catalogue.geojson", ".native-publication-state.json"):
        assert not (output / name).exists()
        assert (site / name).exists()
    css, = output.glob("diagram-*.css")
    assert css.read_text() == "text{fill:red}"

    def read(name):
        path = output / "rivers/Q1" / name
        if compressed:
            assert not path.exists()
            return gzip.decompress(path.with_name(name + ".gz").read_bytes()).decode()
        return path.read_text()

    assert json.loads(read("river.json")) == {"name": "Ö", "events": []}
    assert read("Q1.geojson") == "{}"
    svg = read("Q1.svg")
    assert f'href="../../{css.name}"' in svg
    assert ET.fromstring(svg).find("text").text == "Ö"
    assert "<style>" not in svg
    assert "main_path" in (site / "rivers/Q1/river.json").read_text()
    assert "<style>" in (site / "rivers/Q1/Q1.svg").read_text()


def test_inline_style_and_cache(site, tmp_path):
    output = tmp_path / "public"
    export(site, output)
    app = APP.read_text()
    function = app[app.index("  const diagramStyles"):app.index("  async function fetchJson")]
    subprocess.run(["node", "-e", function + """
const fs = require("node:fs");
const assert = require("node:assert/strict");
let requests = 0;
async function fetchText(url) {
  const path = new URL(url).pathname.replace(/^\\/sub\\//, "");
  if (path.endsWith(".css")) {
    if (++requests === 1) throw Error("offline");
  }
  return fs.readFileSync(path, "utf8");
}
(async () => {
  const url = "https://example.org/sub/rivers/Q1/Q1.svg";
  await assert.rejects(fetchDiagram(url), /offline/);
  const [first, second] = await Promise.all([fetchDiagram(url), fetchDiagram(url)]);
  assert.equal(first, second);
  assert.ok(first.includes("<style>text{fill:red}</style>"));
  assert.equal(requests, 2);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""], cwd=output, check=True)


def test_failed_export_never_publishes_partial_files(site, tmp_path):
    output = tmp_path / "public"
    (site / "rivers/Q1/river.json").write_text("{")
    with pytest.raises(ValueError):
        export(site, output)
    assert not output.exists()
    with pytest.raises(ValueError):
        export(site, site / "public")
    with pytest.raises(ValueError):
        export(site, site)


def test_squashfs_export(site, tmp_path):
    import shutil

    if not all(shutil.which(command) for command in ("mksquashfs", "unsquashfs")):
        pytest.skip("Optional SquashFS tools required")
    pack = runpy.run_path(str(ROOT / "scripts/pack-site.py"))["pack"]
    output = tmp_path / "public"
    image = tmp_path / "site.squashfs"
    with pytest.raises(ValueError):
        pack(site, image)
    export(site, output, True)
    with pytest.raises(ValueError):
        pack(output, output / "nested.squashfs")
    pack(output, image)
    with pytest.raises(ValueError):
        pack(output, image)
    for name in ("web-index.json", "rivers/Q1/Q1.svg.gz", "rivers/Q2/river.json.gz"):
        assert subprocess.check_output(["unsquashfs", "-cat", image, name]) == (output / name).read_bytes()
