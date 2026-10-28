# Website aktualisieren und unveränderte Builds wiederverwenden

## Nur Website-Dateien aktualisieren

```sh
make website
```

Verwendet `BUILD_OUTPUT` aus `build.local.conf` und dessen `site/manifest.json`.
Aktualisiert Webressourcen, Rechtstexte, Gewässer-HTML-Seiten und Sitemaps.
Keine PBF-Geometrie, kein Gewässermodell, kein SVG und kein GeoJSON wird neu
berechnet. Der vorhandene Abschnitt zum OSM-Datenstand bleibt erhalten.
Ein Rust-Neubau ist dafür nicht erforderlich.

Um ein bisher fehlendes Exportdatum zu ergänzen, ausdrücklich die **ursprünglichen
PBF-Dateien dieses Builds** angeben, nicht einen inzwischen neueren Download:

```sh
make website ARGS="--pbf-input var/pbf/dach-latest.osm.pbf"
```

Mehrere `--pbf-input` sind möglich. `osmium fileinfo` liest nur deren Header.
Fehlende Zeitstempel werden als unbekannt angezeigt; Buildzeit und Dateizeit sind
kein Ersatz. `--site-url` und `--web-assets` erlauben abweichende Website-Einstellungen.
Danach veröffentlicht `make upload` wie bisher den vorhandenen `site/`-Ordner.

Die Aktualisierung verwendet dieselben Build-Locks wie Rust und bereitet alle
Dateien vor dem Installieren vor. Einzelne Dateien werden atomar ersetzt; dies
ist kein atomarer Austausch des gesamten Website-Verzeichnisses. Generierte
Diagrammdateien und zusätzliche Catchment-Daten werden nicht angefasst.

## Früher Schnellpfad im nativen inkrementellen Build

Ein erfolgreicher Build speichert `.native-noop-state.json`. Beim folgenden
inkrementellen Lauf werden Eingaben, Laufzeit, Konfiguration, Webressourcen,
Review-State und erzeugte Dateien inhaltlich geprüft. Stimmen sie überein,
entfallen beide PBF-Importe, Regionalindex, Modellaufbau und Finalisierung.
`cache.whole_build_reused` und Nullwerte für die Importzeiten kennzeichnen diesen
Fall. Die Meldung lautet `unchanged build reused; no PBF import or rendering`.

Die Prüfung liest Dateien für SHA-256 blockweise; sie lädt keine OSM-Datensätze.
Sie ist daher weiterhin von Datenmenge und Datenträger abhängig und kein
konstanter Zeitaufwand. Nachläufe des separaten Catchment-Helfers invalidieren
den Schnellpfad nicht. Geänderte Review-Entscheidungen tun dies dagegen schon.

Ohne Checkpoint, nach Änderungen oder bei beschädigten Ausgaben greift der
bisherige Buildpfad. Builds mit fehlerhaften oder zurückgestellten Gewässern
werden nicht als vollständig wiederverwendbar markiert. Nach Installation eines
geänderten Rust-Binaries ist deshalb zunächst ein normaler Lauf erforderlich.

## Noch kein objektspezifischer Änderungsindex

Eine neue PBF oder ein geändertes Rust-Binary invalidiert weiterhin die bisherigen
Gewässer-Checkpoints. Der frühe Schnellpfad ändert diese fachliche Grenze nicht.
Für gezielte Neubauten sind Inhalte aller tatsächlich verwendeten Nodes, Ways,
Relationen und Gebietsgeometrien sowie neu hinzukommende Abhängigkeiten nötig.
Der vorhandene `dataset_fingerprint` bietet bereits Inhaltsprüfsummen einer neu
ermittelten regionalen Auswahl; er ist bislang nur im Review-/Workerpfad
angebunden. Er deckt allein die separat importierten Gebietsgeometrien nicht ab.
Eine Umstellung nur auf Relations-/Way-Versionen wäre daher nicht korrekt.
