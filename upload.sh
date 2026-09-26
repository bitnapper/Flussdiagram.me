#!/bin/sh

rsync -are ssh --delete \
    ./dist-harz/* \
    burnus.net:/jails/flussdiagramme/usr/local/www/

apprise \
    --title "Upload finished" \
    --body "Uploading Flussdiagram.me via rsync to burnus.net net finished."
