#!/bin/sh
set -eu
repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"
# No PBF is chosen implicitly: it may have been updated since the last build.
# Without --pbf-input the already published data-date section is preserved.
PYTHONPATH="$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" \
    BUILD_RUST_COMMAND="$BUILD_RUST_COMMAND" \
    exec "${PYTHON:-python3}" -m flussdiagramme.website_refresh --output "$BUILD_OUTPUT" "$@"
