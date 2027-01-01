#!/bin/sh
# Check the local setup without installing system packages or contacting services.
set -eu
repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
PATH="$repo_root/.venv/bin:$PATH"
export PATH
. "$repo_root/scripts/project-config.sh"

failed=0
for tool in cargo rustc; do
    if ! "$tool" --version >/dev/null 2>&1; then
        echo "Fehler: $tool fehlt oder funktioniert nicht. Rust-Toolchain für den Worker prüfen." >&2
        failed=1
    fi
done

check_tool() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "Hinweis: $1 fehlt ($2)." >&2
    elif [ "${3-}" = version ] && ! "$1" --version >/dev/null 2>&1; then
        echo "Hinweis: $1 ist installiert, startet aber nicht ($2)." >&2
    fi
}

if [ "$BUILD_BROWSER_DIAGRAMS" = 1 ] && [ "$failed" = 0 ]; then
    target=wasm32-unknown-unknown
    libdir=$(rustc --print target-libdir --target "$target" 2>/dev/null) || libdir=
    set -- "$libdir"/libstd-*.rlib
    if [ -z "$libdir" ] || [ ! -f "$1" ]; then
        echo "Hinweis: Rust-Ziel für Browserdiagramme fehlt. Mit rustup target add $target installieren." >&2
    fi
fi
if [ "$BUILD_CATCHMENTS" != none ]; then
    check_tool ogr2ogr "GDAL für den Einzugsgebietsimport" version
fi
check_tool osmium "osmium-tool für PBF-Daten" version
check_tool pyosmium-up-to-date "Python-Paket osmium für inkrementelle PBF-Updates"
check_tool curl "PBF-Download"
check_tool bash "Build- und Upload-Wrapper"
check_tool apprise "optionale Benachrichtigungen"
check_tool rsync "Upload"
check_tool ssh "Upload"
exit "$failed"
