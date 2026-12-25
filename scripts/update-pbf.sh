#!/bin/sh
set -eu
set -f

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"
if [ "${1-}" != "--download" ]; then
    exec bash scripts/notify-job.sh --label PBF-Update --pbf-summary -- sh "$0" --download "$@"
fi

shift
# Use the same local tools for direct, admin and Make invocations.
PATH="$repo_root/.venv/bin:$PATH"
export PATH
require_regions=0
if [ "${1-}" = "--require-regions" ]; then
    require_regions=1
    shift
fi
update_mode=auto
if [ "${1-}" = "--full" ]; then
    update_mode=full
    shift
fi
if [ "$#" -gt 0 ]; then
    PBF_REGIONS="$*"
elif [ "$require_regions" = 0 ]; then
    : "${PBF_REGIONS=europe/dach}"
fi
validate_pbf_regions
compact=${FLUSSDIAGRAMME_PBF_COMPACT:-0}
if [ "$compact" != 1 ]; then
    printf 'PBF-Auswahl: %s\n' "$PBF_REGIONS"
fi

mkdir -p var/pbf
cd var/pbf
partial=
headers=
update_dir=
trap '[ -z "$partial" ] || rm -f -- "$partial"; [ -z "$headers" ] || rm -f -- "$headers"; [ -z "$update_dir" ] || rm -rf -- "$update_dir"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

update_with_diffs() {
    # Only use the selected regional feed, never a planet/default feed.
    replication=$(osmium fileinfo -g header.option.osmosis_replication_base_url "$name" 2>/dev/null) || return 1
    force_download=1
    case "${replication%/}" in
        "https://download.geofabrik.de/$region/updates"|"http://download.geofabrik.de/$region/updates"|\
        "https://download.geofabrik.de/$region-updates"|"http://download.geofabrik.de/$region-updates") ;;
        *) echo "Kein passender Geofabrik-Replikationsserver in $name." >&2; return 1 ;;
    esac
    sequence=$(osmium fileinfo -g header.option.osmosis_replication_sequence_number "$name" 2>/dev/null) || return 1
    case "$sequence" in ''|*[!0-9]*) return 1 ;; esac
    stamp=$(osmium fileinfo -g header.option.osmosis_replication_timestamp "$name" 2>/dev/null) || stamp=
    if [ "$compact" = 1 ]; then
        printf 'Lokal  %s  #%s\n' "${stamp:-unbekannt}" "$sequence"
    else
        printf 'Aktueller Stand: %s (Sequenz %s)\n' "${stamp:-unbekannt}" "$sequence"
    fi
    # Look up only the validated regional feed. If the preview fails, let
    # pyosmium make its normal replication check before falling back.
    state=$(curl --silent --show-error --fail --location --max-time 20 "${replication%/}/state.txt") || state=
    remote_sequence=$(printf '%s\n' "$state" | awk -F= '/^sequenceNumber=[0-9]+$/ {print $2; exit}')
    remote_stamp=$(printf '%s\n' "$state" | awk -F= '/^timestamp=/ {gsub(/\\/, "", $2); print $2; exit}')
    if [ -n "$remote_sequence" ]; then
        if [ "$compact" = 1 ]; then
            printf 'Neu    %s  #%s\n' "${remote_stamp:-unbekannt}" "$remote_sequence"
        else
            printf 'Neuer Stand:     %s (Sequenz %s)\n' "${remote_stamp:-unbekannt}" "$remote_sequence"
        fi
        if [ "$sequence" -ge "$remote_sequence" ]; then
            printf 'Unverändert: %s\n' "$name"
            return 0
        fi
    else
        printf 'Neuer Stand:     wird durch pyosmium geprüft\n'
    fi
    printf 'Lade Änderungen für %s und aktualisiere die PBF …\n' "$name"
    update_dir=$(mktemp -d "./$name.update.part.XXXXXX") || exit 1
    diff_input="$name"
    diff_output="$update_dir/next.osm.pbf"
    while :; do
        diff_status=0
        pyosmium-up-to-date --server "$replication" --format pbf \
            --outfile "$diff_output" "$diff_input" || diff_status=$?
        case "$diff_status" in
            0|1) ;;
            130|143) exit "$diff_status" ;;
            *) return 1 ;;
        esac
        if [ -s "$diff_output" ]; then
            next_sequence=$(osmium fileinfo -g header.option.osmosis_replication_sequence_number "$diff_output" 2>/dev/null) || return 1
            next_replication=$(osmium fileinfo -g header.option.osmosis_replication_base_url "$diff_output" 2>/dev/null) || return 1
            case "$next_sequence" in ''|*[!0-9]*) return 1 ;; esac
            if [ "${next_replication%/}" != "${replication%/}" ] || [ "$next_sequence" -le "$sequence" ]; then
                echo "Diff-Update ohne gültigen Fortschritt für $name." >&2
                return 1
            fi
            mv -- "$diff_output" "$update_dir/current.osm.pbf" || exit 1
            diff_input="$update_dir/current.osm.pbf"
            sequence=$next_sequence
            replication=$next_replication
        elif [ "$diff_status" -ne 0 ] || [ -e "$diff_output" ]; then
            return 1
        fi
        [ "$diff_status" -eq 1 ] || break
    done
    if [ "$diff_input" = "$name" ]; then
        printf 'Unverändert: %s\n' "$name"
    else
        # Download validators describe the old snapshot, not the rewritten PBF.
        rm -f -- "$validator_file" || exit 1
        mv -- "$diff_input" "$name" || exit 1
        printf 'Aktualisiert: %s (Diffs, Sequenz %s)\n' "$name" "$sequence"
    fi
}

for region in $PBF_REGIONS; do
    if [ "$compact" = 1 ] && [ "$selection_count" -gt 1 ]; then
        printf '%s\n' "$region"
    fi
    name="${region##*/}-latest.osm.pbf"
    url="https://download.geofabrik.de/$region-latest.osm.pbf"
    validator_file="$name.http-headers"
    force_download=0
    if [ "$update_mode" = full ]; then
        force_download=1
    elif [ -s "$name" ]; then
        if command -v pyosmium-up-to-date >/dev/null 2>&1 && command -v osmium >/dev/null 2>&1; then
            if update_with_diffs; then
                [ -z "$update_dir" ] || rm -rf -- "$update_dir"
                update_dir=
                continue
            fi
            [ -z "$update_dir" ] || rm -rf -- "$update_dir"
            update_dir=
            echo "Diff-Update nicht möglich für $name; versuche vollständigen Download." >&2
        else
            echo "Diff-Update benötigt pyosmium-up-to-date und osmium; verwende den Download für $name." >&2
        fi
    fi
    partial=$(mktemp "./$name.part.XXXXXX")
    headers=$(mktemp "./$name.headers.part.XXXXXX")
    # Read validators from the final response, not a redirect/proxy.
    set --
    if [ "$force_download" -eq 0 ] && [ -s "$name" ] && [ -s "$validator_file" ]; then
        etag=$(awk '/^HTTP\// {value=""}
            tolower($0) ~ /^etag:/ {sub(/^[^:]*:[[:space:]]*/, ""); sub(/\r$/, ""); value=$0}
            END {print value}' "$validator_file")
        modified=$(awk '/^HTTP\// {value=""}
            tolower($0) ~ /^last-modified:/ {sub(/^[^:]*:[[:space:]]*/, ""); sub(/\r$/, ""); value=$0}
            END {print value}' "$validator_file")
        if [ -n "$etag" ]; then
            set -- --header "If-None-Match: $etag"
        elif [ -n "$modified" ]; then
            set -- --header "If-Modified-Since: $modified"
        fi
    fi
    printf 'Prüfe vollständigen Download für %s …\n' "$name"
    status=$(curl --silent --show-error --fail --location --retry 3 --dump-header "$headers" \
        --write-out '%{http_code}' "$@" --output "$partial" "$url")
    if [ "$status" = 304 ] && [ "$#" -gt 0 ] && [ -s "$name" ]; then
        rm -f -- "$partial" "$headers"
        partial=
        headers=
        printf 'Unverändert: %s\n' "$name"
        continue
    fi
    if [ "$status" != 200 ]; then
        echo "Fehler: Unerwarteter HTTP-Status $status für $region." >&2
        exit 1
    fi
    if [ ! -s "$partial" ]; then
        echo "Fehler: Leerer PBF-Download für $region." >&2
        exit 1
    fi
    # A crash between the moves must cause a fresh download, never a false 304.
    rm -f -- "$validator_file"
    mv -- "$partial" "$name"
    partial=
    mv -- "$headers" "$validator_file"
    headers=
    printf 'Aktualisiert: %s\n' "$name"
done
