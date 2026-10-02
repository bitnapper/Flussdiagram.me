#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"

# Resume is opt-in: it does not detect changed PBF data or render options.
# Usage: ./build.sh [--resume] [other regional-build options]
build_output=dist-harz
expect_output=0
for argument in "$@"; do
    if [ "$expect_output" = 1 ]; then
        build_output=$argument
        expect_output=0
    else
        case "$argument" in
            --output) expect_output=1 ;;
            --output=*) build_output=${argument#--output=} ;;
        esac
    fi
done

exec bash scripts/notify-job.sh --label Build --report "$build_output/build-report.json" -- \
    riverfahrplan-regional-build \
    --jobs 14 \
    --layout-preset metro \
    --pbf-input var/pbf/hamburg-latest.osm.pbf \
    --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
    --pbf-input var/pbf/sachsen-anhalt-latest.osm.pbf \
    --pbf-input var/pbf/thueringen-latest.osm.pbf \
    --output dist-harz \
    "$@"
