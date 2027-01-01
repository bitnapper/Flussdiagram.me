#!/bin/sh
set -eu
set -f

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"
if [ "${1-}" != "--transfer" ]; then
    exec bash scripts/notify-job.sh --label Upload -- sh "$0" --transfer "$@"
fi
shift

# Local configuration selects the build; preserve the existing server path.
source_dir=$BUILD_OUTPUT/site
dry_run=false
non_interactive=false
compare_content=true
delay_updates=true
while [ "$#" -gt 0 ]; do
    case "$1" in
        --source)
            [ "$#" -ge 2 ] || { echo "Fehler: --source benötigt einen Ordner." >&2; exit 2; }
            source_dir=$2
            shift 2
            ;;
        --dry-run) dry_run=true; shift ;;
        --quick) compare_content=false; shift ;;
        --stream) delay_updates=false; shift ;;
        --non-interactive) non_interactive=true; shift ;;
        *) echo "Usage: $0 [--source BUILDODERWEBORDNER] [--dry-run] [--quick] [--stream] [--non-interactive]" >&2; exit 2 ;;
    esac
done

# Accept a native build root as well as an already selected public directory.
# A partial native publication must never fall back to old files in its root.
if [ -d "$source_dir/site" ] || [ -f "$source_dir/.native-build.json" ]; then
    source_dir=$source_dir/site
fi

if [ ! -s "$source_dir/web-index.json" ] || [ ! -d "$source_dir/rivers" ]; then
    echo "Fehler: $source_dir enthält keinen vorbereiteten Build." >&2
    exit 1
fi
# Prefix relative paths to keep colons and leading dashes local to rsync.
case "$source_dir" in
    /*) ;;
    *) source_dir=./$source_dir ;;
esac
remote_shell=ssh
if [ "$non_interactive" = true ]; then
    remote_shell='ssh -o BatchMode=yes -o StrictHostKeyChecking=yes'
fi
# Full indexes are local build inputs. Keep the web index and its tiles public.
set -- -a -e "$remote_shell" --omit-dir-times --delete-delay --stats \
    --exclude='/manifest.json' \
    --exclude='/catalogue.geojson' \
    --exclude='/.native-build.lock' \
    --exclude='.render-state.json' \
    --exclude='/.native-publication-state.json' \
    --exclude='/build-metrics-details.json.gz' \
    --exclude='/build-metrics.json' \
    --exclude='/build-report.json' \
    --exclude='/catchments-audit.csv' \
    --exclude='/catchments-official.csv' \
    --exclude='/catchments-report.json' \
    --exclude='/catchments-state.json' \
    --exclude='/fonts/README.md' \
    --exclude='/icons/README.md' \
    --delete-excluded
# Fresh builds give unchanged files new timestamps. Avoid rebuilding every
# matching file on the receiver, even when the delta contains no new bytes.
if [ "$compare_content" = true ]; then
    set -- "$@" --checksum
fi
# Opt-in streaming makes completed files visible before the transfer ends.
if [ "$delay_updates" = true ]; then
    set -- "$@" --delay-updates
fi
if [ "$dry_run" = true ]; then
    set -- "$@" --dry-run --itemize-changes
else
    set -- "$@" --info=progress2 --outbuf=N
    # The make wrapper renders carriage-return updates on a single line.
    # Avoid thousands of raw file-list messages in the admin job log.
    if [ "${FLUSSDIAGRAMME_PROGRESS_RELAY:-0}" = 1 ]; then
        set -- "$@" --info=flist2
    fi
fi
exec python3 "$repo_root/src/flussdiagramme/build_locks.py" "$source_dir" "$@" -- "$source_dir/" \
    burnus.net:/jails/flussdiagramme/usr/local/www/
