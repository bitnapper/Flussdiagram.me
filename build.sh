#!/bin/sh
set -eu
set -f

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"

# Resume is opt-in: it does not detect changed PBF data or render options.
# Normal builds clear the output first; resume/incremental builds retain it.
# Usage: ./build.sh [--resume|--incremental] [other regional-build options]
build_output=$BUILD_OUTPUT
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

if [ "$BUILD_JOBS" != auto ] && ! printf '%s\n' "$BUILD_JOBS" | awk '/^[0-9]+$/ && $0+0 > 0 { valid=1 } END { exit !valid }'; then
    echo "Fehler: BUILD_JOBS muss auto oder eine positive Ganzzahl sein." >&2
    exit 2
fi

explicit_input=0
for argument in "$@"; do
    case "$argument" in --pbf-input|--pbf-input=*) explicit_input=1 ;; esac
done
if [ "$explicit_input" = 0 ]; then
    validate_pbf_regions
    for region in $PBF_REGIONS; do
        pbf_input="var/pbf/${region##*/}-latest.osm.pbf"
        if [ ! -s "$pbf_input" ]; then
            echo "Fehler: PBF fehlt oder ist leer: $pbf_input. Zuerst make update-pbf ausführen." >&2
            exit 2
        fi
        set -- "$@" --pbf-input "$pbf_input"
    done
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
    --jobs "$BUILD_JOBS" \
    --catchments nlwkn \
    --catchment-jobs 4 \
    --catchment-cache var/catchments/nlwkn-all.geojson \
    --layout-preset metro \
    --output "$BUILD_OUTPUT" \
    "$@"
