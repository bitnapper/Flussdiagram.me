#!/bin/sh
set -e

time riverfahrplan-regional-build \
    --resume \
    --jobs 14 \
    --pbf-input var/pbf/hamburg-latest.osm.pbf \
    --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
    --pbf-input var/pbf/sachsen-anhalt-latest.osm.pbf \
    --pbf-input var/pbf/thueringen-latest.osm.pbf \
    --output dist-harz
#    --region-bbox 9.8,51.3,11.7,52.1 \

apprise --title "Build finished" --body "Build finished"
