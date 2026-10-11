#!/bin/sh
set -eu
set -f
repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"
validate_pbf_regions
for region in $PBF_REGIONS; do
    set -- "$@" --pbf-input "var/pbf/${region##*/}-latest.osm.pbf"
done
exec "${PYTHON:-python3}" scripts/benchmark-build.py --jobs "$BUILD_JOBS" "$@"
