#!/bin/sh
# Optional, read-only validation of generated documents before upload.
set -eu
repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$repo_root"
if [ -z "${SITE:-}" ]; then
    . "$repo_root/scripts/project-config.sh"
    SITE=$BUILD_OUTPUT/site
fi
if [ ! -s "$SITE/index.html" ] || [ ! -s "$SITE/web-index.json" ] || [ ! -s "$SITE/rivers.html" ]; then
    echo "Keine vollständige Website in $SITE. SITE auf das erzeugte site-Verzeichnis setzen." >&2
    exit 2
fi
if [ ! -s "$SITE/manifest.json" ]; then
    echo "Keine vollständige Website in $SITE. manifest.json fehlt oder ist leer." >&2
    exit 2
fi
site=$(CDPATH= cd -- "$SITE" && pwd)
if [ -z "${VNU_JAR:-}" ] && command -v vnu >/dev/null 2>&1; then
    set -- vnu
else
    jar=${VNU_JAR:-var/w3c/vnu.jar}
    if [ ! -r "$jar" ]; then
        echo "Nu HTML Checker fehlt. vnu installieren oder VNU_JAR angeben (siehe WEB.md)." >&2
        exit 2
    fi
    if [ -z "${JAVA:-}" ] && [ -x var/w3c/java ]; then JAVA=var/w3c/java; fi
    set -- "${JAVA:-java}" -Xmx1g -jar "$jar"
fi
# Avoid repeatedly compiling schemas when HTML and SVG files alternate.
result=0
for format in html css svg; do
    echo "Prüfe $format in $site"
    "$@" --format gnu --no-langdetect "--skip-non-$format" "$site" || result=1
done
if [ -n "${SITEMAP_SCHEMAS:-}" ]; then
    for file in "$site"/sitemap*.xml; do
        schema=sitemap
        if [ "$(xmllint --nonet --xpath 'local-name(/*)' "$file")" = sitemapindex ]; then
            schema=siteindex
        fi
        xmllint --nonet --noout --schema "$SITEMAP_SCHEMAS/$schema.xsd" "$file" || result=1
    done
fi
exit "$result"
