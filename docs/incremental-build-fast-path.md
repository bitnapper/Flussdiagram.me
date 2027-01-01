# Website aktualisieren und unveränderte Builds wiederverwenden

## Nur Website-Dateien aktualisieren

```sh
make website
```

Verwendet `BUILD_OUTPUT` aus `config/build.local.conf` und dessen `site/manifest.json`.
Aktualisiert Webressourcen, Rechtstexte, Gewässer-HTML-Seiten, Sitemaps und
`robots.txt`. HTML, Sitemaps und `robots.txt` verwenden dieselben
Rust-Generatoren wie der regionale Build. Der Worker kommt aus
`BUILD_RUST_COMMAND` oder standardmäßig aus
`rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry`.
`--rust-command` überschreibt den Pfad.
Keine PBF-Geometrie, kein Gewässermodell, kein SVG und kein GeoJSON wird neu
berechnet. Der vorhandene Abschnitt zum OSM-Datenstand bleibt erhalten.
Für den lokalen Standardpfad aktualisiert Make den Worker mit Cargo.
Ein separat installierter Worker muss `--refresh-website` unterstützen.

Rust liest das Manifest eintragsweise. Für Sortierung und Statistik bleiben
kompakte Gewässerdaten im Speicher. Die Listen der OSM-Objekte werden dabei
übersprungen. Für alle HTML-Seiten zusammen gilt eine Grenze von 8 GiB.
Der frühere Timeout von fünf Minuten entfällt. Unveränderte Gewässerseiten
bleiben an ihrem Platz, auch wenn das Dateisystem keine Hardlinks unterstützt.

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

Ein vollständig abgeschlossener Build speichert `.native-noop-state.json`, auch
wenn einzelne Gewässer Fehler, Zurückstellungen oder erneuten Prüfbedarf melden. Beim folgenden
inkrementellen Lauf werden Eingaben, Laufzeit, Konfiguration, Webressourcen,
Review-State und erzeugte Dateien inhaltlich geprüft. Stimmen sie überein,
entfallen beide PBF-Importe, Regionalindex, Modellaufbau und Finalisierung.
`cache.whole_build_reused` und Nullwerte für die Importzeiten kennzeichnen diesen
Fall. Die Meldung lautet `unchanged build reused; no PBF import or rendering`.

Das interne Speicherbudget (`retained_limit_bytes`, CLI `--native-cache-mib`)
ist kein Bestandteil der Inhaltsidentität. Insbesondere darf ein schwankender
Wert bei `auto` den Schnellpfad nicht verhindern. Beim normalen Build gilt das
jeweils aktuelle Budget weiterhin. Das Dateigrößenlimit und alle fachlichen
Einstellungen bleiben Bestandteil der Prüfung. Das Receipt verwendet Format 3;
ältere Receipts werden beim nächsten regulären Lauf ersetzt.

Die Prüfung liest Dateien für SHA-256 blockweise; sie lädt keine OSM-Datensätze.
Sie ist daher weiterhin von Datenmenge und Datenträger abhängig und kein
konstanter Zeitaufwand. Nachläufe des separaten Catchment-Helfers invalidieren
den Schnellpfad nicht. Geänderte Review-Entscheidungen tun dies dagegen schon.

Bekannte Fehler behalten Status, Fehlerdetails und die bestehende Exitstatus-
Behandlung. Sie werden nicht als erfolgreiche Cache-Treffer gezählt:
`cache.reused` zählt nur erfolgreiche Gewässer, `cache.known_errors_reused`
zählt übernommene Fehler. Zurückstellungen und Prüfhinweise bleiben erhalten.
Der Review-State wird im Modellprozess unter dessen Lock erfasst. Dadurch sind
auch erstmals angelegte Zurückstellungs-Baselines wiederverwendbar; spätere
Änderungen an Entscheidungen oder Baselines invalidieren den Schnellpfad.

Bekannte Fehler ausdrücklich erneut versuchen:

```sh
FLUSSDIAGRAMME_NATIVE_RETRY_ERRORS=1 make incremental ARGS="--native-cache-mib auto --jobs auto --stats"
```

Dies überspringt den frühen Schnellpfad bei vorhandenen Fehlern. Der normale
Build importiert/indexiert die PBF erneut, verwendet aber weiterhin gültige
Checkpoints erfolgreicher Gewässer. Unveränderte Zurückstellungen bleiben bestehen.
Es ist kein speicherfreier Einzelobjekt-Replay und kein vollständiger Neubau.

Ohne Checkpoint, nach Änderungen oder bei beschädigten Ausgaben greift der
bisherige Buildpfad. Nach Installation eines geänderten Rust-Binaries ist
weiterhin zunächst ein normaler Lauf erforderlich.

Alte Reports ohne Checkpoint werden nicht automatisch übernommen. Die bisherigen
abgeschlossenen Reports enthalten keine vollständige, nachprüfbare Bindung an
Plan und Review-State; die Finalisierungs-Eingabesignatur wurde entfernt. Die
Summen oder `completed: true` allein beweisen weder identische Eingaben noch
identische Einstellungen. Kein Löschen vorhandener Ausgaben ist erforderlich.

## Noch kein objektspezifischer Änderungsindex

Eine neue PBF oder ein geändertes Rust-Binary invalidiert weiterhin die bisherigen
Gewässer-Checkpoints. Der frühe Schnellpfad ändert diese fachliche Grenze nicht.
Für gezielte Neubauten sind Inhalte aller tatsächlich verwendeten Nodes, Ways,
Relationen und Gebietsgeometrien sowie neu hinzukommende Abhängigkeiten nötig.
Der vorhandene `dataset_fingerprint` bietet bereits Inhaltsprüfsummen einer neu
ermittelten regionalen Auswahl; er ist bislang nur im Review-/Workerpfad
angebunden. Er deckt allein die separat importierten Gebietsgeometrien nicht ab.
Eine Umstellung nur auf Relations-/Way-Versionen wäre daher nicht korrekt.
