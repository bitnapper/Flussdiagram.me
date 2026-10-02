#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"
if [ "${1-}" != "--transfer" ]; then
    exec bash scripts/notify-job.sh --label Upload -- sh "$0" --transfer
fi

# Do not replace the published site with an empty or unprepared directory.
if [ ! -s dist-harz/web-index.json ] || [ ! -d dist-harz/rivers ]; then
    echo "Fehler: dist-harz enthält keinen vorbereiteten Build." >&2
    exit 1
fi

# A directory source also includes dotfiles; a shell wildcard does not.
exec rsync -a -e ssh --delete \
    ./dist-germany/ \
    burnus.net:/jails/flussdiagramme/usr/local/www/
