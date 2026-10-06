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
headers=
trap '[ -z "$partial" ] || rm -f -- "$partial"; [ -z "$headers" ] || rm -f -- "$headers"' EXIT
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
    headers=$(mktemp "./$name.headers.part.XXXXXX")
    # Read validators from the final response, not a redirect/proxy.
    validator_file="$name.http-headers"
    set --
    if [ -s "$name" ] && [ -s "$validator_file" ]; then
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
    status=$(curl --fail --location --retry 3 --dump-header "$headers" \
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
