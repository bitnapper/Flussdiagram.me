#!/bin/sh

rsync -avre ssh --delete \
    ./dist-harz/* \
    burnus.net:/jails/flussdiagramme/usr/local/www/

apprise --title "Upload finished" --body "Upload finished"
