#!/bin/sh
set -eu
repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"
if [ "${1-}" != "--transfer" ]; then
    exec bash scripts/notify-job.sh --label Upload -- sh "$0" --transfer "$@"
fi
shift
exec python3 scripts/deploy-site.py "$@"
