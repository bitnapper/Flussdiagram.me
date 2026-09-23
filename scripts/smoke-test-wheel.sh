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

"$python_command" -m venv --system-site-packages "$smoke_root/venv"
"$smoke_root/venv/bin/python" -m pip install --no-deps "${wheels[0]}"

cd -- "$smoke_root/run"
XDG_CACHE_HOME="$smoke_root/cache" \
    "$smoke_root/venv/bin/python" - "$repo_root" "$smoke_root/venv" <<'PY'
from pathlib import Path
import sys

import riverfahrplan
from riverfahrplan.cli import make_parser
from riverfahrplan.query_loader import QueryLoader
from riverfahrplan.resources import default_query_dir, default_web_dir
from riverfahrplan.web_assets import copy_web_assets

repository = Path(sys.argv[1]).resolve()
environment = Path(sys.argv[2]).resolve()
module_path = Path(riverfahrplan.__file__).resolve()
assert not module_path.is_relative_to(repository), module_path
assert module_path.is_relative_to(environment), module_path

arguments = make_parser().parse_args([])
assert Path(arguments.cache_dir) == environment.parent / "cache" / "osm-river-fahrplan"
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
assert f'app.css?v={versions["app.css"]}' in Path("site/index.html").read_text()
assert f'app.css?v={versions["app.css"]}' in Path("site/impressum.html").read_text()
assert f'app.css?v={versions["app.css"]}' in Path("site/datenschutz.html").read_text()
PY

"$smoke_root/venv/bin/riverfahrplan" --help >/dev/null
"$smoke_root/venv/bin/riverfahrplan-regional-build" --help >/dev/null
"$smoke_root/venv/bin/riverfahrplan-web-assets" --help >/dev/null
echo "Wheel smoke test passed."
