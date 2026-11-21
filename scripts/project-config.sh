# Shared local configuration for the operational entry points (POSIX shell).
# The configuration is trusted shell code owned by the operator.
project_config=${RIVERFAHRPLAN_CONFIG:-config/build.local.conf}
# Keep existing checkouts usable while their private configuration is moved.
if [ -z "${RIVERFAHRPLAN_CONFIG-}" ] && [ ! -f "$repo_root/config/build.local.conf" ] && [ -f "$repo_root/build.local.conf" ]; then
    project_config=build.local.conf
fi
case "$project_config" in /*) ;; *) project_config=$repo_root/$project_config ;; esac
if [ -f "$project_config" ]; then
    . "$project_config"
elif [ -n "${RIVERFAHRPLAN_CONFIG-}" ]; then
    echo "Fehler: Konfiguration nicht gefunden: $project_config" >&2
    exit 2
fi
: "${BUILD_OUTPUT=dist-germany}"
: "${BUILD_ENGINE=rust}"
if [ "$BUILD_ENGINE" = rust ]; then
    : "${BUILD_JOBS=auto}"
else
    : "${BUILD_JOBS=14}"
fi
: "${BUILD_NATIVE_CACHE_MIB=auto}"
: "${BUILD_RUST_COMMAND=}"
: "${BUILD_RUNTIME_CONFIG=}"
: "${BUILD_CATCHMENTS=nlwkn}"
: "${BUILD_CATCHMENT_JOBS=4}"
: "${BUILD_CATCHMENT_CACHE=var/catchments/nlwkn-all.geojson}"

validate_pbf_regions() {
    if [ -z "${PBF_REGIONS-}" ]; then
        echo "Fehler: Keine PBF-Auswahl. config/build.local.conf aus config/build.conf.example anlegen oder Extrakte ausdrücklich angeben." >&2
        return 2
    fi
    selection_names=' '
    selection_count=0
    for selection_region in $PBF_REGIONS; do
        if ! printf '%s\n' "$selection_region" | awk '
            /^[a-z0-9]+(-[a-z0-9]+)*(\/[a-z0-9]+(-[a-z0-9]+)*)+$/ { valid=1 }
            END { exit !valid }'; then
            echo "Fehler: Ungültiger Geofabrik-Extrakt: $selection_region (z. B. europe/germany)." >&2
            return 2
        fi
        selection_name=${selection_region##*/}
        case "$selection_names" in
            *" $selection_name "*)
                echo "Fehler: Doppelter PBF-Dateiname für $selection_region; Auswahl muss eindeutige Extraktnamen haben." >&2
                return 2 ;;
        esac
        selection_names="$selection_names$selection_name "
        selection_count=$((selection_count + 1))
    done
    if [ "$selection_count" -eq 0 ]; then
        echo "Fehler: Die PBF-Auswahl ist leer." >&2
        return 2
    fi
}
