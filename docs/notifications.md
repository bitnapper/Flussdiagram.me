# Benachrichtigungen für Build und Upload

`scripts/notify-job.sh` führt einen beliebigen Befehl aus, zeigt dessen Ausgabe weiterhin im Terminal und versendet danach eine Apprise-Nachricht. Bei einem Fehler bleiben der Exit-Status und die letzten Ausgabezeilen erhalten. Eine fehlgeschlagene Apprise-Nachricht ändert den Exit-Status des eigentlichen Befehls nicht. Der Wrapper benötigt Bash und eine bereits eingerichtete `apprise`-Installation.

## Regional-Build

Das eingecheckte `build.sh` verwendet den Wrapper bereits. `./build.sh` berechnet die Gewässer neu; `./build.sh --resume` übernimmt bestehende Ausgaben nur auf ausdrücklichen Wunsch. Der folgende Ausschnitt verwendet dieselben PBFs und denselben Ausgabeordner wie der bisherige Build; `--resume` nur bei unverändertem Datenstand verwenden:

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

Das eingecheckte `upload.sh` verwendet den Wrapper, prüft vor dem Transfer den Web-Index und den Gewässerordner und erhält das bestehende rsync-Ziel. Es übergibt den Quellordner statt eines Shell-Wildcards und nimmt dadurch auch versteckte Dateien mit. Fehlgeschlagene Transfers werden als Fehler gemeldet.

`update-pbf.sh` verwendet ebenfalls den Wrapper. Jeder Download erfolgt mit HTTP-Fehlerprüfung in eine temporäre Datei; nur ein erfolgreicher, nicht leerer Download ersetzt die vorherige PBF. Bei Abbruch oder Fehler wird die temporäre Datei entfernt und der Fehlerstatus beibehalten. Bereits erfolgreich aktualisierte PBFs bleiben erhalten; die fünf Downloads bilden keine gemeinsame Transaktion.
