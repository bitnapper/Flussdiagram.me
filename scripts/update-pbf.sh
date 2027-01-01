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

read_revisions() {
    replication=
    sequence=
    stamp=
    feed="https://download.geofabrik.de/$region-updates"
    diff_reason=
    if [ ! -s "$name" ]; then
        stamp="keine lokale PBF"
        diff_reason=$stamp
    elif ! command -v osmium >/dev/null 2>&1; then
        diff_reason="osmium fehlt"
    else
        stamp=$(osmium fileinfo -g header.option.osmosis_replication_timestamp "$name" 2>/dev/null) || stamp=
        sequence=$(osmium fileinfo -g header.option.osmosis_replication_sequence_number "$name" 2>/dev/null) || sequence=
        replication=$(osmium fileinfo -g header.option.osmosis_replication_base_url "$name" 2>/dev/null) || replication=
        case "$sequence" in ''|*[!0-9]*) sequence=; diff_reason="lokale Sequenz fehlt oder ist ungültig" ;; esac
        # Never request an arbitrary feed from the PBF header.
        case "${replication%/}" in
            "https://download.geofabrik.de/$region/updates"|"http://download.geofabrik.de/$region/updates"|\
            "https://download.geofabrik.de/$region-updates"|"http://download.geofabrik.de/$region-updates")
                feed=${replication%/} ;;
            *) diff_reason="kein passender Geofabrik-Replikationsserver in $name" ;;
        esac
    fi
    if [ "$compact" = 1 ]; then
        printf 'Lokal  %s  #%s\n' "${stamp:-unbekannt}" "${sequence:-?}"
    else
        printf 'Aktueller Stand: %s (Sequenz %s)\n' "${stamp:-unbekannt}" "${sequence:-unbekannt}"
    fi
    state=$(curl --silent --show-error --fail --location --max-time 20 "$feed/state.txt") || state=
    remote_sequence=$(printf '%s\n' "$state" | awk -F= '/^sequenceNumber=[0-9]+$/ {print $2; exit}')
    remote_stamp=$(printf '%s\n' "$state" | awk -F= '/^timestamp=/ {gsub(/\\/, "", $2); print $2; exit}')
    if [ "$compact" = 1 ]; then
        printf 'Neu    %s  #%s\n' "${remote_stamp:-unbekannt}" "${remote_sequence:-?}"
    else
        printf 'Neuer Stand:     %s (Sequenz %s)\n' "${remote_stamp:-unbekannt}" "${remote_sequence:-unbekannt}"
    fi
    if [ -z "$remote_sequence" ]; then
        printf 'Zielsequenz für %s aus %s/state.txt nicht ermittelbar.\n' "$region" "$feed" >&2
    elif [ -z "$diff_reason" ] && [ "$sequence" -lt "$remote_sequence" ]; then
        gap=$((remote_sequence - sequence))
        unit=Sequenzschritte
        [ "$gap" -ne 1 ] || unit=Sequenzschritt
        printf 'Rückstand für %s: %s %s\n' "$region" "$gap" "$unit"
    fi
}

update_with_diffs() {
    printf 'Diff-Update für %s ab Sequenz %s …\n' "$name" "$sequence"
    update_dir=$(mktemp -d "./$name.update.part.XXXXXX") || exit 1
    diff_input="$name"
    diff_output="$update_dir/next.osm.pbf"
    while :; do
        diff_status=0
        # pyosmium can spend minutes merging a single batch without logging.
        python3 -u - "$diff_output" "$sequence" "$$" <<'PYTHON' &
import os
import sys
import time

output, sequence, parent = sys.argv[1:]
start = time.monotonic()
while True:
    time.sleep(15)
    if os.getppid() != int(parent):
        break
    try:
        size = os.path.getsize(output)
    except OSError:
        size = 0
    progress = f"{size / 2**20:.1f} MiB geschrieben" if size else "noch keine Ausgabedaten"
    print(f"Diff ab #{sequence} · {int(time.monotonic() - start)} s · {progress}")
PYTHON
        monitor=$!
        pyosmium-up-to-date --server "$replication" --format pbf \
            --outfile "$diff_output" "$diff_input" || diff_status=$?
        kill "$monitor" 2>/dev/null || :
        wait "$monitor" 2>/dev/null || :
        case "$diff_status" in
            0|1) ;;
            130|143) exit "$diff_status" ;;
            *) echo "pyosmium-up-to-date: Exitstatus $diff_status." >&2; return 1 ;;
        esac
        if [ -s "$diff_output" ]; then
            next_sequence=$(osmium fileinfo -g header.option.osmosis_replication_sequence_number "$diff_output" 2>/dev/null) || next_sequence=
            next_replication=$(osmium fileinfo -g header.option.osmosis_replication_base_url "$diff_output" 2>/dev/null) || next_replication=
            case "$next_sequence" in ''|*[!0-9]*) echo "Ungültige Sequenz in der Diff-Ausgabe." >&2; return 1 ;; esac
            if [ "${next_replication%/}" != "${replication%/}" ] || [ "$next_sequence" -le "$sequence" ]; then
                echo "Diff-Update ohne gültigen Fortschritt für $name." >&2
                return 1
            fi
            mv -- "$diff_output" "$update_dir/current.osm.pbf" || exit 1
            diff_input="$update_dir/current.osm.pbf"
            sequence=$next_sequence
            replication=$next_replication
            printf 'Diff-Paket abgeschlossen: Sequenz %s (Ziel %s)\n' "$sequence" "${remote_sequence:-unbekannt}"
        elif [ "$diff_status" -ne 0 ] || [ -e "$diff_output" ]; then
            echo "Fehlende oder leere Diff-Ausgabe (Exitstatus $diff_status)." >&2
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
    read_revisions
    # Diff batches may advance sequence without changing the installed file.
    local_sequence=
    if [ -z "$diff_reason" ]; then local_sequence=$sequence; fi
    if [ "$update_mode" = full ]; then
        force_download=1
        echo "Voll-Download für $name angefordert (--full)."
    elif [ -z "$diff_reason" ] && [ -n "$remote_sequence" ] && [ "$sequence" -ge "$remote_sequence" ]; then
        printf 'Unverändert: %s\n' "$name"
        continue
    elif ! command -v pyosmium-up-to-date >/dev/null 2>&1; then
        echo "Download für $name: ${diff_reason:-pyosmium-up-to-date fehlt}." >&2
    elif [ -n "$diff_reason" ]; then
        echo "Download für $name: $diff_reason." >&2
        if [ -s "$name" ] && command -v osmium >/dev/null 2>&1; then
            force_download=1
        fi
    else
        if update_with_diffs; then
            rm -rf -- "$update_dir"
            update_dir=
            continue
        fi
        rm -rf -- "$update_dir"
        update_dir=
        force_download=1
        echo "Diff-Update nicht möglich für $name, versuche vollständigen Download." >&2
    fi
    if ! command -v osmium >/dev/null 2>&1; then
        echo "Fehler: Für die PBF-Prüfung wird osmium-tool benötigt." >&2
        exit 1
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
    status=$(curl --show-error --fail --location --retry 3 --dump-header "$headers" \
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
    printf 'Prüfe heruntergeladene PBF für %s …\n' "$region"
    python3 "$repo_root/scripts/validate-pbf.py" "$partial" "$region" "$local_sequence" "$stamp"
    # A crash between the moves must cause a fresh download, never a false 304.
    rm -f -- "$validator_file"
    mv -- "$partial" "$name"
    partial=
    mv -- "$headers" "$validator_file"
    headers=
    printf 'Aktualisiert: %s\n' "$name"
done
