# Gesamtlauf für niedersächsische GKZ und Einzugsgebiete

Ein Gesamtlauf kann alle vorhandenen Gewässer eines Buildordners gegen den gesamten NLWKN-Datenbestand prüfen und eindeutige Einzugsgebiete importieren. Er ist unabhängig vom PBF-Build und kann deshalb nachträglich ausgeführt werden. Der Dienst enthält auch Gewässer und Teileinzugsgebiete über die Landesgrenze hinaus; „gesamter NLWKN-Bestand“ ist keine Garantie für die vollständige Darstellung jedes niedersächsischen Gewässers. Quelle, Abrufdatum und die tatsächlich geprüfte Auswahl stehen im Bericht.

## Erst nur die GKZ prüfen

Nach `git pull` und `pip install -e '.[dev]'`:

```sh
flussdiagramme-catchments \
  --output dist-germany \
  --all \
  --audit-only \
  --cache var/catchments/nlwkn-all.geojson
```

Für den Harz-Build `dist-germany` durch `dist-harz` ersetzen. Ohne `--input` ist NLWKN die Standardquelle; `--nlwkn` darf weiterhin ausdrücklich angegeben werden. `--gkz` und `--river-id` sind beim Gesamtlauf nicht nötig. Die Prüfung liest ausschließlich die Gewässer aus dem aktuellen `manifest.json`; unregistrierte ältere Dateien im Buildordner werden nicht als aktuelle Gewässer behandelt.

`--audit-only` lädt zuerst nur die amtlichen Attribute und benötigt keine Polygonverarbeitung. Es verändert keine vorhandenen Einzugsgebietsdateien, keinen Einzugsgebietsindex und keine Diagramme. Es erzeugt:

- `catchments-audit.csv`: alle Gewässer im Build, vorhandene GKZ, Ergebnis der Zuordnung, Ursache und mögliche amtliche Namenstreffer.
- `catchments-official.csv`: alle im Abruf explizit nachgewiesenen amtlichen Gewässerkennzahlen, Namen und zugeordnete Build-IDs. Auch amtliche Gewässer ohne Gegenstück im Build stehen hier.
- `catchments-report.json`: vollständiger Bericht mit Zusammenfassungen, Herkunft, Datenauswahl, Quellenproblemen und wiederverwendbaren GKZ-Belegen.

Die amtliche Gewässerliste umfasst Datensätze, in denen `gkz` und `gwz` übereinstimmen. Hierarchische Abschnitts-/Teilgebietsnummern werden nicht als zusätzliche Gewässer ausgegeben. Amtliche Datensätze ohne gültige Gebietskennzahl stehen ausdrücklich unter `source_issues`; sie brechen die Prüfung verwendbarer Datensätze nicht ab.

## Wikidata für alle geprüften Kandidaten abgleichen

Die Belege des Prüflaufs können direkt verwendet werden, auch wenn noch keine Einzugsgebietspolygone importiert sind:

```sh
flussdiagramme-wikidata-gkz-export \
  --output dist-germany \
  --audit dist-germany/catchments-report.json \
  --review gkz-review.csv \
  --quickstatements gkz-import.txt \
  --official-input var/catchments/nlwkn-all.inventory.json
```

Damit werden die eindeutig bestätigten Zuordnungen und die im amtlichen Bestand erkannten Prüfkandidaten gegen aktuelle Wikidata-Aussagen geprüft. Reine Namenstreffer bestätigen keine Kennzahl und erzeugen keine ausführbaren Statements. Fehlende Wikidata-IDs bleiben Prüfkandidaten. Amtliche Gewässer ohne zugeordnetes Build-Item stehen weiterhin in `catchments-official.csv`; für sie werden keine Wikidata-Items anhand von Namen geraten. Details zum Konfliktbericht stehen in [wikidata-gkz.md](wikidata-gkz.md).

## Alle eindeutigen Einzugsgebiete importieren

```sh
flussdiagramme-catchments \
  --output dist-germany \
  --all \
  --jobs 4 \
  --cache var/catchments/nlwkn-all.geojson
```

Hier wird der vollständige Polygonbestand einmal heruntergeladen und außerhalb der veröffentlichten Webseite gespeichert. Beim nächsten Lauf wird derselbe Cache verwendet. Zur ausdrücklichen Aktualisierung `--refresh` ergänzen. Ein voller Polygonabruf aktualisiert auch die danebenliegende Attributdatei; ein reiner Audit-Abruf lädt nur Attribute. Quelle und Abrufdatum der jeweiligen Datei bleiben erhalten. Mit `--input datei.geojson` ist ein reproduzierbarer Offline-Lauf möglich. Bei einem Teilabruf, etwa nur der Oker, lautet der Berichtsumfang `provided_file`, nicht `whole_nlwkn_layer`.

Die Zuordnung verlangt eine einzelne gültige `ref:fgkz` an den exakten Hauptlauf-Objekten und einen eindeutig passenden amtlichen `gwz`-Datensatz samt Namen und Quellenbeleg. Zwei Build-Gewässer mit derselben Kennzahl werden als mehrdeutig zurückgestellt. Fehlende oder widersprüchliche Kennzahlen, Namensabweichungen und nicht nachgewiesene Codes werden berichtet. Ein möglicher Namenstreffer erscheint nur als Prüfhilfe. Codes werden weder anhand des Namens noch durch Abschneiden von Ziffern geraten.

Bis zu 32 Worker sind möglich; sie bereiten Polygone parallel vor. Nur der Hauptprozess veröffentlicht Ergebnisse und aktualisiert den gemeinsamen Index. Die Anzahl wartender Ergebnisse ist begrenzt, damit nicht alle vorbereiteten GeoJSONs gleichzeitig im Speicher liegen. Ein fehlerhaftes Gewässer wird einzeln gemeldet und blockiert die anderen Gewässer nicht.

Unveränderte Ergebnisse werden wiederverwendet: Der Fingerabdruck umfasst die Quelldatei, den relevanten Gewässerdatensatz und die Importimplementierung. Der veröffentlichte Dateipfad sowie Größe und Änderungszeit müssen noch zum gespeicherten Zustand passen. Quellenänderungen, relevante OSM-Metadatenänderungen, Codeänderungen und veränderte Ausgabedateien lösen eine neue Vorbereitung aus. `catchments-state.json` speichert dafür den Zustand. Es handelt sich um einen separaten Einzugsgebiets-Cache, nicht um eine Änderung der PBF-/SVG-Resume-Regeln.

Automatisch importierte Gebiete werden aus dem aktuellen Index entfernt, wenn ihre Zuordnung bei einem späteren vollständigen Lauf nicht mehr bestätigt werden kann. Alte Inhaltsdateien bleiben für bereits gecachte Seiten erhalten. Manuell importierte Gebiete werden bei einer fehlenden automatischen Zuordnung beibehalten und im Bericht entsprechend gekennzeichnet. Der Audit-Modus entfernt auch solche automatischen Gebiete nicht.

## In den regionalen Build integrieren

Den bestehenden Aufruf ergänzen:

```sh
flussdiagramme-regional-build \
  --jobs 14 \
  --pbf-input var/pbf/hamburg-latest.osm.pbf \
  --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
  --pbf-input var/pbf/sachsen-anhalt-latest.osm.pbf \
  --pbf-input var/pbf/thueringen-latest.osm.pbf \
  --output dist-harz \
  --catchments nlwkn \
  --catchment-jobs 4 \
  --catchment-cache var/catchments/nlwkn-all.geojson
```

Der Zusatzschritt läuft nach dem Rendering und verwendet denselben Code wie der separate Gesamtlauf. Ohne `--catchments` bleibt der bisherige Ablauf erhalten. Standardmäßig verwendet der Zusatz höchstens vier Worker aus der gewählten Render-Parallelität; `--catchment-jobs` setzt eine eigene Zahl. `--refresh-catchments` aktualisiert den Polygoncache ausdrücklich.

`build-report.json` erhält eine Zusammenfassung mit dem Verweis auf `catchments-report.json`, die Quellenangaben und die Flächenabdeckung. `build-metrics.json` enthält die zusätzliche Dauer unter `catchments_seconds`. Fehler des optionalen Dienstes werden ausgewiesen und verhindern nicht die Veröffentlichung erfolgreich gerenderter Diagramme. Ein alter Auditbericht wird in diesem Fall als fehlgeschlagen ersetzt, damit er nicht als aktueller erfolgreicher Prüflauf verwendet werden kann. Der Wikidata-Export bleibt ein ausdrücklich gestarteter, separater Schritt und schreibt weiterhin nicht nach Wikidata.
