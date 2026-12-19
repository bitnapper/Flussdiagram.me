#!/usr/bin/env bash
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)

usage() {
  echo "Usage: $0 REGION.osm.pbf OUTPUT_DIR [--pbf-input OTHER.osm.pbf ...] [--osmium-command PATH]" >&2
}

if (( $# < 2 )); then
  usage
  exit 2
fi

pbf_input=$1
output_dir=$2
shift 2

if [[ ! -f "$pbf_input" ]]; then
  echo "PBF input not found: $pbf_input" >&2
  exit 1
fi
# Native builds keep their public snapshot below the build root.
if [[ -d "$output_dir/site" || -f "$output_dir/.native-build.json" ]]; then
  output_dir=$output_dir/site
fi
if [[ ! -f "$output_dir/manifest.json" ]]; then
  echo "Manifest not found: $output_dir/manifest.json" >&2
  echo "Render the diagram cases into OUTPUT_DIR before building the regional site." >&2
  exit 1
fi

if [[ -x "$repo_root/.venv/bin/flussdiagramme-catalogue" ]]; then
  catalogue_runner=("$repo_root/.venv/bin/flussdiagramme-catalogue")
  web_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/python" -m flussdiagramme.web_assets)
elif command -v flussdiagramme-catalogue >/dev/null 2>&1; then
  catalogue_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" flussdiagramme-catalogue)
  web_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python3 -m flussdiagramme.web_assets)
else
  catalogue_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python -m flussdiagramme.catalogue_cli)
  web_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python -m flussdiagramme.web_assets)
fi

"${catalogue_runner[@]}" \
  --pbf-input "$pbf_input" \
  --manifest "$output_dir/manifest.json" \
  --output "$output_dir/catalogue.geojson" \
  "$@"

"${web_runner[@]}" "$output_dir"
echo "Static regional site prepared in $output_dir"

