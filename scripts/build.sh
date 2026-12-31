#!/bin/sh
set -eu
set -f

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"

# Resume is opt-in: it does not detect changed PBF data or render options.
# Normal builds clear the output first; resume/incremental builds retain it.
# Usage: scripts/build.sh [--resume|--incremental] [other regional-build options]
build_output=$BUILD_OUTPUT
build_engine=$BUILD_ENGINE
local_worker=rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
build_rust_command=${BUILD_RUST_COMMAND:-$local_worker}
build_runtime_config=${BUILD_RUNTIME_CONFIG:-config/native-runtime.json}
build_jobs=$BUILD_JOBS
build_native_cache_mib=$BUILD_NATIVE_CACHE_MIB
expect_setting=
clean_output=1
for argument in "$@"; do
    if [ -n "$expect_setting" ]; then
        case "$expect_setting" in
            output) build_output=$argument ;;
            engine) build_engine=$argument ;;
            rust) build_rust_command=$argument ;;
            runtime) build_runtime_config=$argument ;;
            jobs) build_jobs=$argument ;;
            memory) build_native_cache_mib=$argument ;;
        esac
        expect_setting=
    else
        case "$argument" in
            --resume|--incremental) clean_output=0 ;;
            --output) expect_setting=output ;;
            --output=*) build_output=${argument#--output=} ;;
            --build-engine) expect_setting=engine ;;
            --build-engine=*) build_engine=${argument#--build-engine=} ;;
            --rust-command) expect_setting=rust ;;
            --rust-command=*) build_rust_command=${argument#--rust-command=} ;;
            --runtime-config) expect_setting=runtime ;;
            --runtime-config=*) build_runtime_config=${argument#--runtime-config=} ;;
            --jobs) expect_setting=jobs ;;
            --jobs=*) build_jobs=${argument#--jobs=} ;;
            --native-cache-mib) expect_setting=memory ;;
            --native-cache-mib=*) build_native_cache_mib=${argument#--native-cache-mib=} ;;
        esac
    fi
done

if [ -n "$expect_setting" ] || [ -z "$build_output" ]; then
    echo "Fehler: Build-Option benötigt einen Wert oder --output ist leer." >&2
    exit 2
fi

case "$build_engine" in
    rust) ;;
    *) echo "Fehler: BUILD_ENGINE muss rust sein; der Python-Build wurde entfernt." >&2; exit 2 ;;
esac
case "$BUILD_CATCHMENTS" in
    none|catchment-de|nlwkn) ;;
    *) echo "Fehler: BUILD_CATCHMENTS muss none oder catchment-de sein." >&2; exit 2 ;;
esac
if [ "$BUILD_CATCHMENTS" != none ] && ! printf '%s\n' "$BUILD_CATCHMENT_JOBS" | awk '/^[0-9]+$/ && $0+0 >= 1 && $0+0 <= 32 { valid=1 } END { exit !valid }'; then
    echo "Fehler: BUILD_CATCHMENT_JOBS muss zwischen 1 und 32 liegen." >&2
    exit 2
fi
if [ "$build_engine" = rust ]; then
    if [ "$build_native_cache_mib" != auto ] && ! printf '%s\n' "$build_native_cache_mib" | awk '/^[0-9]+$/ && $0+0 > 0 { valid=1 } END { exit !valid }'; then
        echo "Fehler: BUILD_NATIVE_CACHE_MIB muss auto oder eine positive MiB-Zahl sein." >&2
        exit 2
    fi
    case "$BUILD_BROWSER_DIAGRAMS" in
        0|1) ;;
        *) echo "Fehler: BUILD_BROWSER_DIAGRAMS muss 0 oder 1 sein." >&2; exit 2 ;;
    esac
    if [ "${FLUSSDIAGRAMME_BUILD_LOCAL_WORKER:-0}" = 1 ]; then
        case "$build_rust_command" in
            "$local_worker"|"./$local_worker"|"$repo_root/$local_worker")
                sh scripts/build-worker.sh
                ;;
        esac
    fi
    if [ ! -f "$build_rust_command" ] || [ ! -x "$build_rust_command" ]; then
        echo "Fehler: Rust-Worker fehlt oder ist nicht ausführbar: $build_rust_command (BUILD_RUST_COMMAND oder --rust-command)." >&2
        exit 2
    fi
    if [ "$build_jobs" != auto ] && ! printf '%s\n' "$build_jobs" | awk '/^[0-9]+$/ && $0+0 >= 1 && $0+0 <= 32 { valid=1 } END { exit !valid }'; then
        echo "Fehler: Rust --jobs muss auto oder 1..32 sein." >&2
        exit 2
    fi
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

if [ "$build_engine" = rust ] && { [ ! -f "$build_runtime_config" ] || [ ! -s "$build_runtime_config" ]; }; then
    if [ -z "$build_runtime_config" ]; then
        echo "Fehler: --runtime-config benötigt einen Dateipfad." >&2
        exit 2
    fi
    PYTHONPATH="$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" \
        "${PYTHON:-python3}" scripts/create-native-runtime-config.py "$build_runtime_config" || exit 2
fi

unset FLUSSDIAGRAMME_BROWSER_WASM
if [ "$BUILD_BROWSER_DIAGRAMS" = 1 ]; then
    cargo build --locked --release --target wasm32-unknown-unknown \
        --manifest-path rust/browser-diagrams/Cargo.toml --target-dir rust/browser-diagrams/target || {
        echo "WebAssembly-Build fehlgeschlagen. Bei fehlendem Rust-Ziel: rustup target add wasm32-unknown-unknown" >&2
        exit 1
    }
    export FLUSSDIAGRAMME_BROWSER_WASM="$repo_root/rust/browser-diagrams/target/wasm32-unknown-unknown/release/browser_diagrams.wasm"
fi

unset FLUSSDIAGRAMME_PREVIOUS_HTML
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
    # Keep only candidate pages outside the cleaned output until publication.
    if [ -d "$cleanup_dir/site/rivers" ]; then
        FLUSSDIAGRAMME_PREVIOUS_HTML=$(mktemp -d "$repo_root/.dist-previous-html.XXXXXXXX")
        export FLUSSDIAGRAMME_PREVIOUS_HTML
        trap 'rm -rf -- "$FLUSSDIAGRAMME_PREVIOUS_HTML"' EXIT
        "${PYTHON:-python3}" src/flussdiagramme/seo_reuse.py "$cleanup_dir/site" "$FLUSSDIAGRAMME_PREVIOUS_HTML"
    fi
    echo "Cleanup: $build_output"
    find "$cleanup_dir" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
fi

if [ "$build_engine" = rust ]; then
    set -- flussdiagramme-regional-build --build-engine rust \
        --rust-command "$build_rust_command" --runtime-config "$build_runtime_config" \
        --native-cache-mib "$build_native_cache_mib" \
        --jobs "$BUILD_JOBS" --layout-preset metro --output "$BUILD_OUTPUT" "$@"
    if [ "$BUILD_CATCHMENTS" != none ]; then
        set -- sh scripts/native-build-with-catchments.sh "$build_output" \
            "$BUILD_CATCHMENT_CACHE" "$BUILD_CATCHMENT_JOBS" -- "$@"
    fi
fi
set -- bash scripts/notify-job.sh --label Build --report "$build_output/build-report.json" -- "$@"
if [ -n "${FLUSSDIAGRAMME_PREVIOUS_HTML:-}" ]; then
    # Return to this shell so the EXIT trap removes the temporary links.
    "$@"
else
    exec "$@"
fi
