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

Das eingecheckte `upload.sh` verwendet den Wrapper und veröffentlicht einen geprüften Release-Stand. Ablauf und einmalige nginx-Umstellung stehen unten. Fehlgeschlagene Transfers werden als Fehler gemeldet.

`update-pbf.sh` verwendet ebenfalls den Wrapper. Jeder Download erfolgt mit HTTP-Fehlerprüfung in eine temporäre Datei; nur ein erfolgreicher, nicht leerer Download ersetzt die vorherige PBF. Bei Abbruch oder Fehler wird die temporäre Datei entfernt und der Fehlerstatus beibehalten. Bereits erfolgreich aktualisierte PBFs bleiben erhalten; die fünf Downloads bilden keine gemeinsame Transaktion.

## Upload ohne teilveröffentlichten Stand

`upload.sh` verwendet nun `scripts/deploy-site.py`. Der Build wird zuerst lokal auf vollständigen Web-Index, aktuelle Katalogkacheln und JSON/SVG/GeoJSON der veröffentlichten Gewässer geprüft. Nur die im Web-Index enthaltenen Gewässer werden übertragen; veraltete Gewässerverzeichnisse und interne `.render-state.json` bleiben draußen. Andere Webdateien einschließlich `.well-known` werden übernommen.

Voraussetzungen: lokal Python 3 und rsync; auf dem SSH-Host Python 3.9 oder neuer und rsync. Python wird auf `burnus.net` ausgeführt, nicht innerhalb der nginx-Jail. Der SSH-Benutzer benötigt Schreibrechte auf `/jails/flussdiagramme/usr/local/www-deploy`. Release-Verzeichnisse müssen auf demselben Dateisystem liegen, damit Hardlinks möglich sind. Bei fehlenden Voraussetzungen bricht der Upload ab; es gibt keinen Rückfall auf direktes Überschreiben der laufenden Website.

```sh
./upload.sh --dry-run
./upload.sh
# Andere Quelle oder eigener Host/Zielordner:
./upload.sh --source dist-germany --host burnus.net \
  --root /jails/flussdiagramme/usr/local/www-deploy
```

`--dry-run` prüft ausschließlich lokale Dateien und berechnet deren Prüfsummen; es führt keine SSH-/rsync-Aktionen aus und zeigt keine entfernte Transferdifferenz. Build und Upload dürfen nicht gleichzeitig denselben Quellordner ändern. Der normale Upload legt unter `www-deploy/releases/<ID>` eine neue Version an. `rsync --checksum` erkennt identische Inhalte auch nach neu geschriebenen Zeitstempeln; `--link-dest` übernimmt unveränderte Dateien aus der bisherigen Version als Hardlinks. Es werden keine Optionen für Änderungen in bestehenden Dateien (`--inplace`) verwendet. Die rsync-Statistik zeigt den Transferumfang.

Vor Veröffentlichung überprüft der SSH-Host alle Dateien anhand einer lokal erstellten SHA-256-Inventarliste. Erst nach vollständiger Übertragung und Prüfung wird `www-deploy/current` durch atomaren Symlink-Austausch umgeschaltet. Transfer- oder Prüffehler lassen den bisherigen Symlink unverändert. Gleichzeitige Uploads werden durch `upload.lock` ausgeschlossen. Fehlerstatus und Veröffentlichungsausgabe gehen weiterhin an den Apprise-Wrapper. Abgebrochene SSH-Verbindungen können eine Sperre hinterlassen; vor manueller Entfernung des Ordners `upload.lock` muss geprüft werden, dass kein Upload mehr läuft. Unfertige Releases sind nicht veröffentlicht.

### Einmalige nginx-Umstellung

Das bisherige `/usr/local/www` bleibt unangetastet. Der erste erfolgreiche Upload bereitet den neuen Stand vor; die bestehende Website verwendet ihn erst nach dieser einmaligen Konfigurationsänderung. In der nginx-Jail die bisherige `root`-Direktive des betreffenden `server`-Blocks ersetzen:

```nginx
root /usr/local/www-deploy/current;
```

Die vorbereitete Zeile steht in [`deploy/nginx-root.conf`](../deploy/nginx-root.conf). Sie ersetzt die bisherige Root-Direktive; nicht zusätzlich eine zweite `root`-Direktive einfügen. Danach innerhalb der Jail:

```sh
nginx -t && service nginx reload
```

Andere Serverblöcke und die vorhandenen Header-/Cache-Konfigurationen bleiben erhalten. Bei anderen SSH-Zielpfaden den nginx-Pfad entsprechend der Sicht innerhalb der Jail anpassen. Vor der Umstellung muss ein erfolgreicher Upload erfolgt sein und `current/index.html` vorhanden sein. Auf dem alten Webpfad findet keine automatische Migration oder Löschung statt.

### Aufbewahrung und Grenzen

Frühere Releases bleiben für einen Rollback erhalten; es gibt keine automatische Löschung. Unveränderte Dateien teilen Speicher über Hardlinks, veränderte Dateien benötigen zusätzlichen Platz. Nicht mehr gewünschte, inaktive Releases und fehlgeschlagene Staging-Verzeichnisse können nach Prüfung entfernt werden. Niemals das Ziel des aktiven `current`-Symlinks löschen. Ein Rollback erfolgt durch denselben atomaren Symlink-Wechsel auf ein geprüftes älteres Release; dabei keine laufende Upload-Sperre umgehen.

Der Wechsel verhindert die Veröffentlichung eines halb übertragenen Verzeichnisstands. Er bindet jedoch mehrere HTTP-Anfragen eines bereits geöffneten Browser-Tabs nicht an eine bestimmte Release-Version. Ein Tab mit altem Web-Index kann nach dem Wechsel neue Dateien unter stabilen Gewässer-URLs laden; bei Problemen die Seite neu laden. Katalogkacheln mit Inhaltshash und die im Build erhaltene vorherige Kachelversion bleiben nutzbar. SHA-256-Prüfungen lesen die Inhalte lokal und auf dem Server; gespart werden Übertragung und doppelte Speicherung unveränderter Dateien, nicht sämtliche Festplatten-I/O.
