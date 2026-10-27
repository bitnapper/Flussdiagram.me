#!/bin/sh
# Keep the official-data/network helper outside the Rust PBF/model pipeline.
set -eu
[ "$#" -ge 5 ] && [ "$4" = -- ] || { echo 'Usage: native-build-with-catchments.sh OUTPUT CACHE JOBS -- COMMAND ...' >&2; exit 2; }
native_output=$1
native_catchment_cache=$2
native_catchment_jobs=$3
shift 4
for argument in "$@"; do
    if [ "$argument" = --stats ]; then
        exec python3 -m riverfahrplan.native_build_output \
            "$native_output" "$native_catchment_cache" "$native_catchment_jobs" -- "$@"
    fi
done
"$@"
exec riverfahrplan-catchments --output "$native_output/site" --all --nlwkn \
    --cache "$native_catchment_cache" --jobs "$native_catchment_jobs"
