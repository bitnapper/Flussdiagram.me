#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"

# Resume is opt-in: it does not detect changed PBF data or render options.
# Normal builds clear the output first; resume/incremental builds retain it.
# Usage: ./build.sh [--resume|--incremental] [other regional-build options]
build_output=dist-germany
expect_output=0
clean_output=1
for argument in "$@"; do
    if [ "$expect_output" = 1 ]; then
        build_output=$argument
        expect_output=0
    else
        case "$argument" in
            --resume|--incremental) clean_output=0 ;;
            --output) expect_output=1 ;;
            --output=*) build_output=${argument#--output=} ;;
        esac
    fi
done

if [ "$expect_output" = 1 ] || [ -z "$build_output" ]; then
    echo "Fehler: --output benötigt ein Verzeichnis." >&2
    exit 2
fi

if [ "$clean_output" = 1 ] && { [ -e "$build_output" ] || [ -L "$build_output" ]; }; then
    if [ -L "${build_output%/}" ] || [ ! -d "$build_output" ]; then
        echo "Fehler: Cleanup-Ziel muss ein echtes Verzeichnis sein: $build_output" >&2
        exit 2
    fi
    cleanup_dir=$(CDPATH= cd -- "$build_output" && pwd -P)
    cleanup_parent=$(dirname -- "$cleanup_dir")
    cleanup_name=$(basename -- "$cleanup_dir")
    case "$cleanup_name" in
        dist-?*) ;;
        *) echo "Fehler: Cleanup ist nur für dist-*-Buildverzeichnisse erlaubt." >&2; exit 2 ;;
    esac
    if [ "$cleanup_parent" != "$repo_root" ]; then
        echo "Fehler: Cleanup-Ziel muss direkt im Projektverzeichnis liegen." >&2
        exit 2
    fi
    if [ ! -f "$cleanup_dir/build-report.json" ] && [ ! -f "$cleanup_dir/web-index.json" ] &&
       [ -n "$(ls -A "$cleanup_dir")" ]; then
        echo "Fehler: Cleanup-Ziel enthält keinen erkennbaren Build: $build_output" >&2
        exit 2
    fi
    echo "Cleanup: $build_output"
    find "$cleanup_dir" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
fi

exec bash scripts/notify-job.sh --label Build --report "$build_output/build-report.json" -- \
    riverfahrplan-regional-build \
    --jobs 14 \
    --catchments nlwkn \
    --catchment-jobs 4 \
    --catchment-cache var/catchments/nlwkn-all.geojson \
    --layout-preset metro \
    --pbf-input var/pbf/germany-latest.osm.pbf \
    --output dist-germany \
    "$@"
