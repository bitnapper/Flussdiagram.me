#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$repo_root"
if [ "${1-}" != "--download" ]; then
    exec bash scripts/notify-job.sh --label PBF-Update -- sh "$0" --download
fi

mkdir -p var/pbf
cd var/pbf
partial=
trap '[ -z "$partial" ] || rm -f -- "$partial"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for region in hamburg niedersachsen sachsen-anhalt thueringen germany; do
    name="$region-latest.osm.pbf"
    if [ "$region" = germany ]; then
        url="https://download.geofabrik.de/europe/$name"
    else
        url="https://download.geofabrik.de/europe/germany/$name"
    fi
    partial=$(mktemp "./$name.part.XXXXXX")
    curl --fail --location --retry 3 --output "$partial" "$url"
    if [ ! -s "$partial" ]; then
        echo "Fehler: Leerer PBF-Download für $region." >&2
        exit 1
    fi
    mv -- "$partial" "$name"
    partial=
    printf 'Aktualisiert: %s\n' "$name"
done
