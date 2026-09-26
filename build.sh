#!/bin/sh

riverfahrplan-regional-build \
    --jobs 14 \
    --pbf-input var/pbf/hamburg-latest.osm.pbf \
    --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
    --pbf-input var/pbf/sachsen-anhalt-latest.osm.pbf \
    --pbf-input var/pbf/thueringen-latest.osm.pbf \
    --region-bbox 9.8,51.3,11.7,52.1 \
    --output dist-harz

apprise --title "Build finished" --body "Build finished"
