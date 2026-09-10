#!/usr/bin/env bash

# Rendert eine kleine Vergleichsserie als Standalone-, Debug-, Embedded- und
# unverlinktes SVG. Nur der erste Lauf fragt OSM/Overpass ab.
# Die Testfälle stehen absichtlich direkt am Ende dieser Datei, damit sie ohne
# weitere Konfiguration ergänzt oder ausgetauscht werden können.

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
    # Immer den ausgecheckten Projektstand verwenden. Ein global installiertes
    # riverfahrplan kann älter sein, obwohl das Repository bereits aktuell ist.
    runner=(uv run --project "$repo_root" riverfahrplan)
    manifest_runner=(uv run --project "$repo_root" riverfahrplan-manifest)
elif [[ -x "$repo_root/.venv/bin/riverfahrplan" ]]; then
    # Eine lokale Standard-venv funktioniert auch auf Systemen ohne uv und
    # benötigt keine globale Installation.
    runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/riverfahrplan")
    manifest_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" "$repo_root/.venv/bin/python" -m riverfahrplan.manifest)
elif command -v riverfahrplan >/dev/null 2>&1; then
    # Die installierte Kommandohülle liefert Python und Abhängigkeiten; über
    # PYTHONPATH wird trotzdem der Code aus diesem Checkout importiert.
    runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" riverfahrplan)
    manifest_runner=(env "PYTHONPATH=$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" python3 -m riverfahrplan.manifest)
else
    echo "Fehler: Weder uv noch riverfahrplan wurde gefunden." >&2
    exit 127
fi

mkdir -p -- "$output_dir"
summary="$output_dir/summary.tsv"
printf 'name\twikidata\tmode\tstatus\tlog\n' >"$summary"
failures=0
manifest_case_dirs=()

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
            --river-json-output "$case_dir/river.json"
            --geojson-output "$case_dir/$wikidata_id.geojson"
            --svg-output "$case_dir/$wikidata_id.svg"
            "$@"
        )
    else
        # Das bereits berechnete Modell wird nur erneut gerendert. Dieser Lauf
        # greift weder auf den Query-Cache noch auf eine Overpass-API zu.
        args=(
            --river-json-input "$case_dir/river.json"
            --svg-output "$case_dir/$wikidata_id-$mode.svg"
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

    # Der Standalone-Lauf lädt und berechnet einmalig. Alle weiteren Modi
    # lesen nur dessen River-JSON und starten keine weitere Overpass-Abfrage.
    if render_one "$slug" "$wikidata_id" "$name" standalone "${normal_options[@]}"; then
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

    # Kleine Pause zwischen Gewässern, damit eine neu aufgebaute Serie den
    # öffentlichen Overpass-Dienst nicht unnötig in schneller Folge belastet.
    sleep 2
done <<'EOF'
# slug|Wikidata-ID|Anzeigename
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

if ! "${manifest_runner[@]}" \
    --output "$output_dir/manifest.json" \
    "${manifest_case_dirs[@]}"; then
    echo "Fehler: manifest.json konnte nicht erzeugt werden." >&2
    ((failures += 1))
fi

echo
echo "Fertig: $case_number Testfälle, $failures fehlgeschlagene Renderings."
echo "Übersicht: $summary"
echo "Web-Manifest: $output_dir/manifest.json"

((failures == 0))
