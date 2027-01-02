# Benachrichtigungen für Build und Upload

`scripts/notify-job.sh` führt einen beliebigen Befehl aus, zeigt dessen Ausgabe weiterhin im Terminal und versendet danach eine Apprise-Nachricht. Bei einem Fehler bleiben der Exit-Status und die letzten Ausgabezeilen erhalten. Eine fehlgeschlagene Apprise-Nachricht ändert den Exit-Status des eigentlichen Befehls nicht. Der Wrapper benötigt Bash und eine bereits eingerichtete `apprise`-Installation.

Nach dem Benachrichtigungsversuch lautet die letzte Protokollzeile `Abschluss: <Auftrag> erfolgreich`,
`Abschluss: <Auftrag> fehlgeschlagen (Exit …)` oder bei einem erfolgreichen
Buildprozess mit einzelnen Gewässerfehlern `Abschluss: Build mit … Gewässerfehlern`.
Sie steht nach dem Benachrichtigungsversuch und beschreibt den eigentlichen
Auftrag. Auch die Admin-Konsole verwendet dessen Exit-Status.

`Warnung: Apprise-Benachrichtigung fehlgeschlagen (Exit …); Auftragsstatus
unverändert.` betrifft ausschließlich den Versand. Die konkrete Apprise-Ausgabe
steht unmittelbar davor. Der Wrapper aktiviert mit `--verbose` auch Apprise-
Warnungen, die Apprise sonst standardmäßig ausblendet; Debug-Protokollierung
wird nicht aktiviert. Der Rückgabestatus allein benennt keine Fehlerursache.
Die Benachrichtigungen werden durch diese Warnung nicht automatisch deaktiviert.

## Regional-Build

`make build` und `make incremental` verwenden den Benachrichtigungswrapper
über `scripts/build.sh`. `make build` ersetzt die bisherige Ausgabe.
`make incremental` prüft vorhandene Ergebnisse und verwendet passende wieder.

Für die Abschlussmeldung liest `notification_report.py` den Bericht mit
`ijson` in kleinen Blöcken bis zum Dateiende. Es behält nur die benötigten
Werte aus `summary`, `cache`, `cleanup` und `slowest_phase`. Die Listen der
Gewässer und Dateien werden dabei nicht im Speicher aufgebaut. Ungültiges
JSON nach der Zusammenfassung führt weiterhin zu einem Fehler.

Der Wrapper prüft bei `--report`, dass `build-report.json` **während dieses Laufs** geschrieben wurde. Eine alte Datei kann deshalb nicht mehr als Erfolg durchgehen. Die Meldung enthält Anzahl der gerenderten Gewässer und Fehler; bei einzelnen Renderfehlern lautet der Titel „Build mit … Gewässerfehlern“. Der Kommando-Exit-Status bleibt in diesem Fall erhalten. Soll jeder einzelne Renderfehler zum Exit-Status 1 führen, `--fail-on-render-error` zum Build-Befehl hinzufügen.

## Upload

Für einen einzelnen Transferbefehl gilt das gleiche Muster:

```sh
bash scripts/notify-job.sh --label Upload -- rsync [bisherige Optionen und Ziele]
```

Das eingecheckte `scripts/upload.sh` verwendet den Wrapper, prüft vor dem Transfer Web-Index und Gewässerordner und behält das bestehende Ziel `/jails/flussdiagramme/usr/local/www/` auf `burnus.net`. Standardquelle ist `BUILD_OUTPUT` aus `config/build.local.conf`, ohne Konfiguration weiterhin `dist-germany`. Fehlgeschlagene Transfers werden als Fehler gemeldet.

`scripts/update-pbf.sh` verwendet ebenfalls den Wrapper und lädt nur die in `PBF_REGIONS` ausgewählten Geofabrik-Extrakte (oder ausdrücklich als Argumente übergebenen Regionen). Die gemeinsame Einrichtung für Makefile, Download, Build und Upload ist in [REGIONAL.md](../REGIONAL.md#einrichtung-im-checkout) beschrieben. Jeder Download erfolgt mit HTTP-Fehlerprüfung in eine temporäre Datei; erst nach vollständiger Prüfung mit Osmium ersetzt der Download die vorherige PBF. Bei Abbruch oder Fehler wird die temporäre Datei entfernt und der Fehlerstatus beibehalten. Bereits erfolgreich aktualisierte PBFs bleiben erhalten; die ausdrücklich ausgewählten Downloads bilden keine gemeinsame Transaktion.

## Inkrementeller Upload

```sh
scripts/upload.sh --dry-run
scripts/upload.sh
# Abweichenden Buildordner auswählen:
scripts/upload.sh --source dist-harz --dry-run
```

`--checksum` vergleicht Inhalte statt nur Größe und Zeitstempel. Identische Dateien werden nicht erneut übertragen, auch wenn der Build sie neu geschrieben hat. Dafür müssen lokale und entfernte Dateiinhalte gelesen werden. `--delay-updates` hält aktualisierte Dateien bis zum Ende des Transfers zurück; `--delete-delay` verschiebt Löschungen auf dessen Ende. `--stats` zeigt den Transferumfang. `--dry-run` verbindet sich mit dem bisherigen Server und zeigt geplante Änderungen und Löschungen, ohne Dateien zu ändern. Interne `.render-state.json`-Dateien werden nicht hochgeladen.

Standardmäßig vergleicht rsync die Inhalte auf beiden Rechnern.
`make upload` zeigt auch mit `--quick` den Aufbau der Dateiliste an.
Sobald rsync die Gesamtzahl und die verbleibenden Einträge meldet, zeigt
„Abgleich“ den Anteil der geprüften Einträge einschließlich Verzeichnissen.
Bei `--stream` kann die Gesamtzahl anfangs noch wachsen. Solange rsync keine
feste Gesamtzahl meldet, bleibt die ursprüngliche rsync-Anzeige sichtbar.
Nach zehn Sekunden ohne neue Ausgabe bleibt der letzte Stand im Terminal
sichtbar. Daneben erscheint die Zeit seit der letzten Meldung, bei wenig
Platz etwa als „+130 s“. Die angezeigte Rate stammt vom letzten Stand.
Die angezeigte Rate misst nicht die Auslastung der SSH-Verbindung.
Auch bei 100 % Abgleich kann der abschließende Dateiwechsel noch laufen.
Maßgeblich ist die Abschlussmeldung.
Für die Auswertung sind die Anzahl übertragener Dateien, die tatsächlich
gesendeten Bytes und die Gesamtdauer maßgeblich. Verzeichniszeitstempel
werden nicht synchronisiert.

- `make upload ARGS="--quick"` vergleicht wie bisher Größe und Änderungszeit.
  Das ist besonders nach `make incremental` sinnvoll, weil der Build die
  Änderungszeiten identischer Katalogkacheln, des Webindex und komprimierter
  Gewässerdetails nach Möglichkeit beibehält. Gleich große Änderungen mit identischer
  Änderungszeit können unentdeckt bleiben.
- `make upload ARGS="--stream"` ersetzt fertig übertragene Dateien sofort.
  Das vermeidet die zusätzlichen temporären Verzeichnisse von
  `--delay-updates`. Während des Uploads und nach einem Abbruch können
  alte und neue Dateien gemeinsam sichtbar sein. Löschungen erfolgen
  weiterhin am Ende. Die Option lässt sich mit `--quick` und `--dry-run` kombinieren.

Der Upload bleibt ein einzelner rsync-Aufruf über SSH, ohne Python-Helfer auf dem Server, Release-Verzeichnisse, serverseitige Sperren oder nginx-Umstellung. Es erfolgt weiterhin ein Verzeichnisabgleich: Remote-Dateien, die im lokalen Quellordner fehlen, werden gelöscht. Alte Gewässerverzeichnisse, die noch im lokalen Buildordner liegen, bleiben auch im Ziel; ein Abgleich mit dem Web-Index findet hier nicht statt. Eine [lokale Sperre pro Ausgabeordner](../REGIONAL.md) verhindert, dass ein Build während des Uploads die Quelldateien ersetzt.

Dies ist keine atomare Veröffentlichung des gesamten Webstands. Während der abschließenden Dateiwechsel oder bei einem Abbruch in dieser Phase kann ein gemischter Stand entstehen. Für atomare Veröffentlichung wäre eine separate, vorher abgestimmte Erweiterung nötig.

Falls nginx bereits nach #303 auf `/usr/local/www-deploy/current` umgestellt wurde, nach erfolgreichem Upload ins bisherige Ziel die Root-Direktive wieder auf `/usr/local/www` setzen und innerhalb der Jail `nginx -t && service nginx reload` ausführen. Falls noch keine Umstellung erfolgt ist, ist keine Konfigurationsänderung nötig. Bestehende Release-Verzeichnisse werden weder benutzt noch automatisch gelöscht.

Build-Benachrichtigungen nennen neu gebaute, wiederverwendete und fehlgeschlagene Gewässer getrennt. Außerdem zeigen sie die langsamste gemessene Build-Phase samt Sekunden aus `build-report.json`, einschließlich PBF-Laden, falls dessen Dauer vorliegt. Ältere Berichte ohne neue Zähler werden weiterhin unterstützt: Neu gebaut entspricht dann erfolgreichen Diagrammen minus vorhandener Wiederverwendungszahl. Eine Phase wird nur angezeigt, wenn sie im Bericht gespeichert ist; es wird keine zusätzliche Metrikdatei eingelesen.

## PBF-Updates mit Geofabrik-Diffs

Bei vorhandenen PBFs versucht `make update-pbf` zuerst ein Diff-Update mit
`pyosmium-up-to-date` und `osmium fileinfo`. `make setup` installiert
`pyosmium-up-to-date` über das Python-Paket `osmium` in der Projektumgebung.
Das Update-Skript durchsucht zuerst `.venv/bin`. Das separate Programm
`osmium` aus `osmium-tool` muss über den PATH erreichbar sein.
Fehlt `pyosmium-up-to-date`, bleibt der Voll-Download verfügbar.
Für die Prüfung des Downloads ist `osmium-tool` erforderlich.

Vor der Auswahl des Verfahrens zeigt das Skript den lokalen PBF-Stand
und den Stand des regionalen Geofabrik-Feeds aus `state.txt` an. Bei
vergleichbaren Sequenzen nennt es auch den Rückstand. Ist die Abfrage
erfolglos, prüft Pyosmium den Feed beim Diff-Update selbst. Bei längeren
Diff-Paketen erscheinen alle 15 Sekunden die Laufzeit des Pakets und die
Größe der temporären PBF. Die Größe lässt keinen sicheren Rückschluss auf
den prozentualen Fortschritt zu. Nach jedem Paket erscheint die erreichte
Sequenz. Beim Voll-Download zeigt curl den Transferfortschritt an. Der
Snapshot kann vom Feed abweichen, daher wird seine Sequenz nach dem
Download separat angezeigt, sofern sie mit `osmium` lesbar ist.

Der PBF-Header muss eine numerische Replikationssequenz und den passenden
Geofabrik-Feed der ausgewählten Region enthalten. Planet-Feeds und Feeds anderer
Regionen werden nicht verwendet. Fehlende oder unbrauchbare Angaben führen zum
Voll-Download. Der Updater prüft auch, ob die benötigten Diffs noch verfügbar sind.

Änderungen werden in ein temporäres Verzeichnis auf demselben Dateisystem
geschrieben. Rückgabestatus 1 bedeutet einen Zwischenstand; weitere Pakete werden
angewendet, solange die Sequenz fortschreitet. Erst bei vollständig erfolgreichem
Abschluss ersetzt die neue PBF die alte Datei. Fehler verwerfen alle temporären
Zwischenstände und versuchen den Voll-Download; scheitert dieser ebenfalls,
bleibt die alte PBF erhalten. Abbruchstatus 130/143 startet keinen Rückfall.
Die ausgewählten Regionen werden weiterhin einzeln aktualisiert.

Ohne neue Änderungen bleiben Bytes und Zeitstempel erhalten. Nach angewendeten
Diffs wird der bisherige HTTP-Validator entfernt, da er zum alten Download gehört.
Die Benachrichtigung zählt auch Diff-Updates als aktualisierte Dateien.
Das spart Downloads, benötigt lokal aber weiterhin das Lesen und Schreiben
der PBF sowie Platz für temporäre Ausgaben. Der anschließende Build bleibt
unverändert.

Ein vollständiger, unbedingter Snapshot-Download lässt sich erzwingen:

```sh
make update-pbf ARGS="--full"
# oder mit ausdrücklicher Auswahl:
scripts/update-pbf.sh --full europe/dach
```

## Download-Rückfall bei unveränderten Dateien

`scripts/update-pbf.sh` speichert nach jedem erfolgreichen Download die HTTP-Antwortheader neben der PBF als `<name>.osm.pbf.http-headers`. Bei späteren Download-Abfragen sendet es den ETag als `If-None-Match`; fehlt ein ETag, nutzt es `Last-Modified` als `If-Modified-Since`. Nur die Header der letzten HTTP-Antwort zählen, nicht die einer Weiterleitung. HTTP 304 meldet `Unverändert` und lässt Inhalt, Zeitstempel und gespeicherte Header unverändert. HTTP 200 ersetzt nach erfolgreichem, nicht leerem Download die PBF atomar und speichert die neuen Header. HTTP-Fehler, leere Downloads und unerwartete Statuscodes ersetzen keine vorhandene Datei.

Im Download-Rückfall werden bestehende PBFs ohne gespeicherte HTTP-Serverangaben beim ersten Aufruf einmal vollständig heruntergeladen. Der bisherige lokale Dateizeitstempel ist kein verlässlicher Serverzeitstempel. Fehlt die PBF oder ist sie leer, wird auch bei vorhandenen Headern unbedingt heruntergeladen. Fehlen beide Validatoren in einer erfolgreichen Serverantwort, lädt der nächste Aufruf ebenfalls unbedingt neu. Die Headerdateien gehören zur lokalen Downloadverwaltung unter `var/pbf`, nicht ins Webverzeichnis. Die Abfrage benötigt kein Parsen der Geofabrik-HTML-Seite. Ein Server- oder Spiegelwechsel mit anderem ETag kann einen erneuten Download auslösen.
