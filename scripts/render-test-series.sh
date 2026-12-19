#!/usr/bin/env bash

# Render a small comparison series as standalone, debug, embedded, and unlinked
# SVG files. Only the first run queries OSM/Overpass. Test cases intentionally
# live at the end of this file so they can be changed without extra config.

set -uo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo_root=$(cd -- "$script_dir/.." && pwd)
output_dir="$repo_root/test-output"
refresh_cache=0

usage() {
    cat <<'EOF'
Aufruf: scripts/render-test-series.sh [OPTIONEN]

Optionen:
  --output-dir VERZEICHNIS  Ausgabeordner (Standard: test-output im Repository)
  --refresh-cache           OSM-Daten beim normalen Lauf neu laden
  -h, --help                diese Hilfe anzeigen
EOF
}

while (($#)); do
    case "$1" in
        --output-dir)
            if (($# < 2)); then
                echo "Fehler: --output-dir benötigt ein Verzeichnis." >&2
                exit 2
            fi
            output_dir=$2
            shift 2
            ;;
        --refresh-cache)
            refresh_cache=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Fehler: unbekannte Option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

if command -v uv >/dev/null 2>&1; then
    # Always use the checked-out project. A global installation may be older.
    runner=(uv run --project "$repo_root" flussdiagramme)
    manifest_runner=(uv run --project "$repo_root" flussdiagramme-manifest)
    catalogue_runner=(uv run --project "$repo_root" flussdiagramme-catalogue)
    web_runner=(uv run --project "$repo_root" flussdiagramme-web-assets)
elif [[ -x "$repo_root/.venv/bin/flussdiagramme" ]]; then
    # A conventional local virtual environment works without uv or a global install.
    runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/flussdiagramme")
    manifest_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/python" -m flussdiagramme.manifest)
    catalogue_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/python" -m flussdiagramme.catalogue_cli)
    web_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/python" -m flussdiagramme.web_assets)
elif command -v flussdiagramme >/dev/null 2>&1; then
    # The installed command supplies Python and dependencies; PYTHONPATH still
    # ensures that imports come from this checkout.
    runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" flussdiagramme)
    manifest_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python3 -m flussdiagramme.manifest)
    catalogue_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python3 -m flussdiagramme.catalogue_cli)
    web_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python3 -m flussdiagramme.web_assets)
else
    echo "Fehler: Weder uv noch flussdiagramme wurde gefunden." >&2
    exit 127
fi

mkdir -p -- "$output_dir"
summary="$output_dir/summary.tsv"
printf 'name\twikidata\tmode\tstatus\tlog\n' >"$summary"
failures=0
manifest_case_dirs=()
catalogue_osm_args=()

render_one() {
    local slug=$1
    local wikidata_id=$2
    local name=$3
    local mode=$4
    shift 4

    local case_dir="$output_dir/$slug"
    mkdir -p -- "$case_dir"

    local -a args
    if [[ "$mode" == standalone ]]; then
        args=(
            "$wikidata_id"
            --cache-dir "$repo_root/cache"
            --osm-output "$case_dir/osm.json"
            --river-json-output "$case_dir/river.json"
            --geojson-output "$case_dir/$wikidata_id.geojson"
            --svg-output "$case_dir/$wikidata_id-standalone.svg"
            --waterway-link-mode standalone
            "$@"
        )
    else
        # Re-render the existing model without touching the query cache or API.
        local svg_path="$case_dir/$wikidata_id-$mode.svg"
        if [[ "$mode" == embedded ]]; then
            svg_path="$case_dir/$wikidata_id.svg"
        fi
        args=(
            --river-json-input "$case_dir/river.json"
            --svg-output "$svg_path"
            "$@"
        )
    fi

    echo
    echo "=== $name ($wikidata_id) — $mode ==="
    if "${runner[@]}" "${args[@]}" 2>&1 | tee "$case_dir/$mode.log"; then
        printf '%s\t%s\t%s\tok\t%s\n' \
            "$name" "$wikidata_id" "$mode" "$case_dir/$mode.log" >>"$summary"
        return 0
    else
        printf '%s\t%s\t%s\tFEHLER\t%s\n' \
            "$name" "$wikidata_id" "$mode" "$case_dir/$mode.log" >>"$summary"
        ((failures += 1))
        return 1
    fi
}

case_number=0
while IFS='|' read -r slug wikidata_id name; do
    [[ -z "$slug" || "$slug" == \#* ]] && continue
    ((case_number += 1))
    case_dir="$output_dir/$slug"

    normal_options=()
    if ((refresh_cache)); then
        normal_options+=(--refresh-cache)
    fi

    # Load and calculate once. Every other mode reads the resulting River JSON.
    if render_one "$slug" "$wikidata_id" "$name" standalone "${normal_options[@]}"; then
        catalogue_osm_args+=(--osm-input "$case_dir/osm.json")
        render_one "$slug" "$wikidata_id" "$name" debug --debug
        if render_one "$slug" "$wikidata_id" "$name" embedded --embedded; then
            manifest_case_dirs+=("$case_dir")
        fi
        render_one "$slug" "$wikidata_id" "$name" unlinked --waterway-link-mode none
    else
        for skipped_mode in debug embedded unlinked; do
            printf '%s\t%s\t%s\tAUSGELASSEN\t%s\n' \
                "$name" "$wikidata_id" "$skipped_mode" \
                "$case_dir/$skipped_mode.log" >>"$summary"
        done
    fi

    # Avoid sending a rapid sequence of requests to the public Overpass service.
    sleep 2
done <<'EOF'
# slug|Wikidata ID|display name
oder|Q445057|Oder (Harz)
oker|Q701512|Oker
sieber|Q884175|Sieber
soese|Q728884|Söse
radau|Q2125403|Radau
ecker|Q1281562|Ecker
ilse|Q451537|Ilse
rehberger-graben|Q2138905|Rehberger Graben
sieberstollen|Q19921168|Sieberstollen
gruenhirscher-stollen|Q21707224|Grünhirscher Stollen
EOF

manifest_ok=1
if ! "${manifest_runner[@]}" \
    --output "$output_dir/manifest.json" \
    "${manifest_case_dirs[@]}"; then
    echo "Fehler: manifest.json konnte nicht erzeugt werden." >&2
    manifest_ok=0
    ((failures += 1))
fi

catalogue_args=(
    --output "$output_dir/catalogue.geojson"
    "${catalogue_osm_args[@]}"
)
if ((manifest_ok)); then
    catalogue_args+=(--manifest "$output_dir/manifest.json")
fi
if ! "${catalogue_runner[@]}" "${catalogue_args[@]}"; then
    echo "Fehler: catalogue.geojson konnte nicht erzeugt werden." >&2
    ((failures += 1))
fi

if ! "${web_runner[@]}" "$output_dir"; then
    echo "Fehler: Die statische Weboberfläche konnte nicht kopiert werden." >&2
    ((failures += 1))
fi

echo
echo "Fertig: $case_number Testfälle, $failures fehlgeschlagene Renderings."
echo "Übersicht: $summary"
echo "Web-Manifest: $output_dir/manifest.json"
echo "Gewässerkatalog: $output_dir/catalogue.geojson"
echo "Weboberfläche: $output_dir/index.html"

((failures == 0))
