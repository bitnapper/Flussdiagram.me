"""Run a real regional PBF build through the installed base wheel."""
import json
from importlib.util import find_spec
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from riverfahrplan.native_configuration import model_configuration


IDENTITY = "Q12345"
OSM = """<osm version="0.6">
  <node id="1" version="1" lat="51.02" lon="10.0"/>
  <node id="2" version="1" lat="51.01" lon="10.0"/>
  <node id="3" version="1" lat="51.00" lon="10.0"/>
  <way id="10" version="1">
    <nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="waterway" v="river"/><tag k="name" v="Testfluss"/>
  </way>
  <relation id="20" version="1">
    <member type="way" ref="10" role="main_stream"/>
    <tag k="type" v="waterway"/><tag k="waterway" v="river"/>
    <tag k="name" v="Testfluss"/><tag k="wikidata" v="Q12345"/>
  </relation>
</osm>
"""


def check_build(worker):
    assert find_spec("networkx") is None, "Expected the base wheel without NetworkX"
    osmium = shutil.which("osmium")
    if osmium is None:
        raise SystemExit("The native PBF smoke test requires osmium-tool")
    start = model_configuration("start", river_id=IDENTITY)["geodesic_runtime"]
    features = model_configuration("features")
    runtime = {
        "schema_version": 1,
        "geos_library": features["geos_library"],
        "geos_version": features["geos_version"],
        "proj_library": start["library"],
        "proj_version": start["version"],
    }
    with TemporaryDirectory(prefix="riverfahrplan-pbf-") as directory:
        work = Path(directory)
        (work / "input.osm").write_text(OSM, encoding="utf-8")
        (work / "runtime.json").write_text(json.dumps(runtime), encoding="utf-8")
        subprocess.run([osmium, "cat", "input.osm", "-o", "input.osm.pbf"],
                       cwd=work, check=True, timeout=30)
        command = [
            str(Path(sys.executable).with_name("riverfahrplan-regional-build")),
            "--pbf-input", "input.osm.pbf", "--runtime-config", "runtime.json",
            "--rust-command", str(worker), "--osmium-command", osmium,
            "--output", "dist", "--wikidata-id", IDENTITY,
            "--jobs", "1", "--native-cache-mib", "1024", "--fail-on-render-error",
        ]
        subprocess.run(command, cwd=work, check=True, timeout=120)
        report_path = work / "dist/build-report.json"
        report = json.loads(report_path.read_bytes())
        assert report["completed"] and report["cache"]["rebuilt"] == 1, report
        site = work / "dist/site"
        river = site / "rivers" / IDENTITY
        model, geojson, svg = [river / name for name in
                               ("river.json", f"{IDENTITY}.geojson", f"{IDENTITY}.svg")]
        assert json.loads(model.read_bytes())["wikidata_id"] == IDENTITY
        features = json.loads(geojson.read_bytes())
        assert features["type"] == "FeatureCollection" and features["features"]
        assert ElementTree.parse(svg).getroot().tag == "{http://www.w3.org/2000/svg}svg"
        assert (site / "index.html").stat().st_size > 0
        published = {path: path.read_bytes() for path in (model, geojson, svg)}

        subprocess.run([*command, "--incremental"], cwd=work, check=True, timeout=120)
        report = json.loads(report_path.read_bytes())
        cache = report["cache"]
        assert report["completed"] and cache["whole_build_reused"], report
        assert cache["rebuilt"] == 0 and cache["reused"] == 1, cache
        assert report["timings"]["import_seconds"] == 0, report["timings"]
        for path, content in published.items():
            assert path.read_bytes() == content, path


if __name__ == "__main__":
    check_build(Path(sys.argv[1]).resolve(strict=True))
