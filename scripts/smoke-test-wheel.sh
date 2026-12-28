#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd -- "$script_dir/.." && pwd)
python_command=${PYTHON:-python3}
smoke_root=$(mktemp -d)
trap 'rm -rf -- "$smoke_root"' EXIT

mkdir -p -- "$smoke_root/wheels" "$smoke_root/run"
"$python_command" -m pip wheel --no-deps --wheel-dir "$smoke_root/wheels" "$repo_root"

wheels=("$smoke_root/wheels/"*.whl)
if (( ${#wheels[@]} != 1 )) || [[ ! -f "${wheels[0]}" ]]; then
    echo "Expected exactly one built wheel." >&2
    exit 1
fi

"$python_command" - "${wheels[0]}" <<'PY'
import sys
import zipfile
with zipfile.ZipFile(sys.argv[1]) as wheel:
    names = wheel.namelist()
    packages = {name.split('/', 1)[0] for name in names if name.endswith('.py')}
    assert packages == {'flussdiagramme'}, packages
    retired = ('graph', 'graph_rust', 'hydrology', 'regional', 'pipeline', 'svg_renderer', 'waterbody_radial')
    assert not any('flussdiagramme/'+module+'.py' in names for module in retired), names
    assert not any("share/man/" in name or name.endswith(".1") for name in names), names
    assert not any("LibertinusSerif" in name and name.endswith(".ttf") for name in names), names
PY

"$python_command" -m venv "$smoke_root/venv"
"$smoke_root/venv/bin/python" -m pip install "${wheels[0]}"

cd -- "$smoke_root/run"
PYTHONPATH="" XDG_CACHE_HOME="$smoke_root/cache" \
    "$smoke_root/venv/bin/python" - "$repo_root" "$smoke_root/venv" <<'PY'
from pathlib import Path
import sys
import subprocess
from importlib.metadata import distribution
from importlib.util import find_spec

import flussdiagramme
from flussdiagramme.cli import make_parser
from flussdiagramme.query_loader import QueryLoader
from flussdiagramme.native_configuration import STAGES, model_configuration
from flussdiagramme.resources import default_query_dir, default_web_dir
from flussdiagramme.web_assets import copy_web_assets

assert find_spec('networkx') is None, 'Base wheel must run without NetworkX'

for stage in STAGES:
    assert model_configuration(stage, river_id='Q445057')['schema_version'] > 0

repository = Path(sys.argv[1]).resolve()
environment = Path(sys.argv[2]).resolve()
module_path = Path(flussdiagramme.__file__).resolve()
assert not module_path.is_relative_to(repository), module_path
assert module_path.is_relative_to(environment), module_path

arguments = make_parser().parse_args([])
assert Path(arguments.cache_dir).resolve() == environment.parent / "cache" / "flussdiagramme"
assert Path(str(arguments.queries)).is_relative_to(environment)

query = QueryLoader(default_query_dir()).render(
    "main_river.overpass", WIKIDATA_ID="Q445057"
)
assert "Q445057" in query
assert "{{WIKIDATA_ID}}" not in query

versions = copy_web_assets(default_web_dir(), "site")
assert Path("site/index.html").is_file()
assert Path("site/vendor/leaflet.js").is_file()
assert Path("site/vendor/LEAFLET-LICENSE").is_file()
for entry in distribution("flussdiagramme").entry_points:
    if entry.group == "console_scripts":
        subprocess.run([str(environment / "bin" / entry.name), "--help"], check=True,
                       stdout=subprocess.DEVNULL)
assert f'app.css?v={versions["app.css"]}' in Path("site/index.html").read_text()
assert f'app.css?v={versions["app.css"]}' in Path("site/impressum.html").read_text()
assert f'app.css?v={versions["app.css"]}' in Path("site/datenschutz.html").read_text()
PY

if [[ -n "${FLUSSDIAGRAMME_TEST_RUST_COMMAND:-}" ]]; then
    PYTHONPATH="" "$smoke_root/venv/bin/python" "$script_dir/smoke-test-native-pbf.py" \
        "$FLUSSDIAGRAMME_TEST_RUST_COMMAND"
fi

echo "Wheel smoke test passed."
