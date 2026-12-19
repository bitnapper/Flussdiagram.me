# Gewässer-Fehlerseiten

Die Website enthält eigene Seiten für 403, 404, 410, 429, 500, 502, 503 und 504.
Eine Vorschau aller Motive liegt nach dem Build unter `/errors/index.html`.
Die Seiten verwenden Petrol/Türkis, B612 und Libertinus wie der Webclient,
unterstützen schmale Bildschirme und Dark Mode und benötigen kein JavaScript.
Schriften werden vom eigenen Server geladen; Systemschriften dienen als Fallback.

## Build und Upload

Die Quelldateien liegen unter `src/flussdiagramme/resources/web/errors/`.
Rust-Website-Publikation und Python-Webasset-Kopierer übernehmen den Ordner
rekursiv. Die Paketdaten-Konfiguration enthält HTML, CSS und PNG-Dateien explizit.
`make upload` überträgt sie mit dem übrigen Webordner; es gibt keinen eigenen
Bildserver oder zusätzlichen Download während des Builds.

Nach einem regulären Build liegen die Dateien beim Rust-Pfad unter
`dist-dach/site/errors/` (bei anderer BUILD_OUTPUT entsprechend).
Ein vorhandener Build kann über den bestehenden Webassets-Befehl aktualisiert
werden; dessen `--help` beschreibt Ausgabe und Quellverzeichnis.

## nginx aktivieren

`deploy/nginx-errors.conf` innerhalb des vorhandenen `server`-Blocks einbinden.
Der vorhandene `root` muss auf den veröffentlichten Webordner zeigen. Bestehende
`location`- und `error_page`-Regeln vorher abgleichen. Danach `nginx -t` ausführen
und erst bei erfolgreicher Prüfung neu laden. Der PR aktiviert keine Serverregel.

Die Zuordnung bewahrt den ursprünglichen Fehlerstatus; es gibt keine Umleitung
mit `=200`. Der Asset-Ordner bleibt öffentlich erreichbar, damit der Browser CSS
und Bilder nachladen kann. Bei Proxy-Betrieb kann im zuständigen Proxy-Block
`proxy_intercept_errors on;` erforderlich sein. Die Dateien lösen weder
Wartungsmodus noch Zugriffssperren oder Rate-Limits aus. Für 429/503 sollte die
jeweilige Serverlogik bei bekanntem Wiederholungszeitpunkt `Retry-After` setzen.

Dokumentation: https://nginx.org/en/docs/http/ngx_http_core_module.html#error_page

## Motive und Herkunft

Alle acht PNG-Illustrationen wurden mit dem eingebauten Imagegen-Werkzeug für
Flussdiagram.me erzeugt. Keine externen Fotos. Die Texte bleiben im HTML und sind
nicht ins Bild eingebrannt. Bildgröße jeweils 1536 × 1024 Pixel.

- 403: geschlossene Schleuse.
- 404: ausgetrocknetes Flussbett und gestrandetes Papierboot.
- 410: abgetrennter Altarm.
- 429: Papierboote warten vor einer Schleuse.
- 500: Treibholz staut sich am Wehr.
- 502: unterbrochene Wasserlaufverbindung.
- 503: Schleusenwartung mit Werkzeug und Rettungsring.
- 504: Papierboot auf einem langen Mäander.

Gemeinsame Promptvorgaben: flat editorial vector-like illustration, gently rounded
dark petrol outlines, near-isometric view, white flow chevrons, restrained palette
#102f3e / #087ea0 / #20a6d6 / #d8f0f7 / #edf4f6, small #e16b36 accents,
landscape 3:2, no text, numbers, logo or watermark. Jeweils ergänzt um das oben
genannte Motiv. Die Bilder sind Illustrationen, keine hydrologischen Diagramme.

## Validierung

Regressionstests prüfen Paketdatenabdeckung, HTML-/Bild-/CSS-Verweise, Bildgrößen,
nginx-Zuordnungen und unveränderte rekursive Übernahme durch den Webasset-Kopierer.
Die Motive wurden visuell geprüft. Eine Browser-Abnahme und ein Test der
produktiven nginx-Konfiguration stehen noch aus.
