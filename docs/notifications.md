# Benachrichtigungen für Build und Upload

`scripts/notify-job.sh` führt einen beliebigen Befehl aus, zeigt dessen Ausgabe weiterhin im Terminal und versendet danach eine Apprise-Nachricht. Bei einem Fehler bleiben der Exit-Status und die letzten Ausgabezeilen erhalten. Eine fehlgeschlagene Apprise-Nachricht ändert den Exit-Status des eigentlichen Befehls nicht. Der Wrapper benötigt Bash und eine bereits eingerichtete `apprise`-Installation.

## Regional-Build

Im lokalen `build.sh` die bisherige, bedingungslose `apprise`-Zeile entfernen und den Build-Befehl mit dem Wrapper aufrufen. Der folgende Ausschnitt verwendet dieselben PBFs und denselben Ausgabeordner wie der bisherige Build; `--resume` nur bei unverändertem Datenstand verwenden:

```sh
#!/bin/sh
set -eu

time bash scripts/notify-job.sh --label Build --report dist-harz/build-report.json -- \
    riverfahrplan-regional-build \
    --jobs 14 \
    --pbf-input var/pbf/hamburg-latest.osm.pbf \
    --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
    --pbf-input var/pbf/sachsen-anhalt-latest.osm.pbf \
    --pbf-input var/pbf/thueringen-latest.osm.pbf \
    --output dist-harz
```

Der Wrapper prüft bei `--report`, dass `build-report.json` **während dieses Laufs** geschrieben wurde. Eine alte Datei kann deshalb nicht mehr als Erfolg durchgehen. Die Meldung enthält Anzahl der gerenderten Gewässer und Fehler; bei einzelnen Renderfehlern lautet der Titel „Build mit … Gewässerfehlern“. Der Kommando-Exit-Status bleibt in diesem Fall erhalten. Soll jeder einzelne Renderfehler zum Exit-Status 1 führen, `--fail-on-render-error` zum Build-Befehl hinzufügen.

## Upload

Für einen einzelnen Transferbefehl gilt das gleiche Muster:

```sh
bash scripts/notify-job.sh --label Upload -- rsync [bisherige Optionen und Ziele]
```

Bei mehreren Upload-Schritten zuerst das lokale `upload.sh` mit `set -eu` gegen übergangene Fehler absichern, vorhandene bedingungslose Apprise-Aufrufe entfernen und danach `bash scripts/notify-job.sh --label Upload -- sh ./upload.sh` verwenden. Für einen sofort einsetzbaren Ersatz des Upload-Skripts müssen dessen Transferbefehle und Ziele bekannt sein.
