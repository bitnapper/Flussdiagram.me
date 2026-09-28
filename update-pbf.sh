#!/bin/sh
#############
#
# Downloading selected OSM PBF Exports
#
# https://download.geofabrik.de/europe/germany.html
#
######
cd var/pbf
curl \
    -L -O https://download.geofabrik.de/europe/germany/hamburg-latest.osm.pbf \
    -L -O https://download.geofabrik.de/europe/germany/niedersachsen-latest.osm.pbf \
    -L -O https://download.geofabrik.de/europe/germany/sachsen-anhalt-latest.osm.pbf \
    -L -O https://download.geofabrik.de/europe/germany/thueringen-latest.osm.pbf \
    -L -O https://download.geofabrik.de/europe/germany-latest.osm.pbf

apprise --title "PBF-Update finished" --body "PBF-Update finished"
