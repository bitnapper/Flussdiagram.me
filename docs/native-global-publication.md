# Globale Datenveröffentlichung im direkten Rust-Build

Schema 127 unterstützt `publication: true` (Standard `false`). Der Plan-Helfer
setzt es mit `--publication` und aktiviert zugleich eingebettete Fluss-SVGs.
Die Ausführung von PBF bis Manifest, Gesamtkatalog, Browserindex und Kacheln läuft
in einem Rust-Prozess. `--areas` und `--waterbodies` bleiben unabhängig wählbar.

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input /daten/region.osm.pbf --river-id Q701512 \
  --output /daten/build --plan /daten/plan.json \
  --areas --waterbodies --publication
riverfahrplan-catalogue-geometry --build-rivers < /daten/plan.json
```

## Datenvertrag

Der vollständige Daten-Snapshot liegt unter `site/`:

* `manifest.json`, `catalogue.geojson` und `web-index.json`;
* `catalogue-tiles/*.geojson` mit den bisherigen inhaltsgebundenen Namen;
* `rivers/ID/river.json`, `ID.svg` und `ID.geojson` je erfolgreichem Gewässer;
* optional `waterbodies/ID/waterbody.json`, `ID.svg` und `ID.geojson`;
* `.native-publication-state.json` als privater Cachezustand.

Die bestehenden Manifest- und Kachelalgorithmen werden wiederverwendet.
Manifest-Einträge akzeptieren weiterhin ausschließlich vollständige,
eingebettete SVG-/Schema-2-GeoJSON-Ausgaben. Ein manuell erstellter Plan mit
`publication: true` und nicht eingebetteten SVGs scheitert vor dem Anlegen des
Ausgabeordners. Die Aktivierung über den Helfer ändert den SVG-Vertrag und
invalidiert deshalb bisherige nicht eingebettete Gewässercheckpoints einmalig.
Bereits eingebettete Gewässer können beim ersten Aktivieren Treffer bleiben.

Der Katalog umfasst sämtliche in den importierten PBFs gefundenen Gewässer,
auch ohne erfolgreiches Diagramm. `diagram_available` ist nur für die im
aktuellen Auftrag erfolgreichen Gewässer wahr. Fehlgeschlagene und nicht
angeforderte alte Ausgabeordner gelangen nicht ins Manifest. Bei aktivierten
Wasserflächen kommen die aktuellen verbundenen Wasserflächen hinzu; ein früherer
Wasserflächen-Snapshot wird bei ausgeschalteter Option nicht übernommen.
Die expliziten PBF-Filter bleiben maßgeblich. Ein leerer Manifestbestand ist gültig.

Die ursprünglichen Gewässercheckpoints behalten ihre bisherigen Dateinamen.
Im Daten-Snapshot werden die kanonischen Webnamen durch Hardlinks hergestellt,
bei nicht unterstütztem Hardlink durch Kopien. Der native Schreiber ersetzt
Gewässerverzeichnisse vollständig, daher bleibt ein bestehender Snapshot während
eines solchen Gewässer-Neubaus auf den bisherigen Dateien. Externe Änderungen
am Inhalt eines Hardlinks ändern beide Ansichten; die nächste Inhaltsprüfung
erkennt diese Beschädigung. Dateien daher über den Build ersetzen.

Dies ist ein Datenbestand. HTML, JavaScript/CSS, SEO-Seiten und Sitemaps werden
hier noch nicht hinzugefügt; `site/` allein ist noch keine vollständige Website.
Die regionale CLI und ihre Backend-Standards bleiben unverändert.

## Cache, Austausch und Fehler

Die eigene Signatur bindet den nativen Buildkontext, die sortierten erfolgreichen
Gewässer samt Dateihashes und die aktivierte Wasserflächenauswahl samt Dateien.
Ein Treffer prüft sämtliche Snapshotdateien einschließlich Größen und SHA-256.
Zusätzliche, fehlende, beschädigte und verlinkte Dateien erzwingen einen Neubau
des gesamten Daten-Snapshots. Ein reiner Site-Fehltreffer benötigt keine neuen
Gewässermodelle oder Wasserflächen. Die Dateigrenze gilt auch bei Treffern.

Rust erzeugt und prüft den neuen Bestand vollständig im privaten Staging und
ersetzt dann `site/` unter der bestehenden Buildsperre. Das Austauschjournal
`.native-site-backup` stellt beim nächsten Start ein fehlendes Ziel wieder her
oder entfernt das Backup nach bereits installiertem Ziel. Ziel und Backup dürfen
keine Symlinks sein. Auswahlwechsel entfernen alte Dateien mit dem gesamten
Snapshot. Es handelt sich um Wiederaufnahme nach Prozessabbruch, nicht um eine
Dateisystemtransaktion mit garantierter Ausfallsicherheit bei Stromverlust.
Beim Austausch kann der Zielpfad zwischen den beiden Umbenennungen kurz fehlen.

Ein globaler Fehler liefert Exit 1 und bestätigt keinen vollständigen Build.
Der vorherige Site-Snapshot und bereits bestätigte Gewässer-/Wasserflächen-
Checkpoints bleiben erhalten. Ein Wiederholungsauftrag kann diese Checkpoints
nutzen. Ohne `publication` bleibt ein bestehender Site-Snapshot unangetastet.

Die Veröffentlichung prüft eine Planschätzung gegen das gemeinsame verbleibende
Retained-Budget. Quelle und Indizes zählen mit, der Gebietsindex ist zuvor
freigegeben. Vorübergehende Aufbereitungs-, Geometrie- und Serializerallokationen
sind damit keine harte RSS-Grenze. Abschließend müssen alle Retained-Zähler null
sein.

`build-report.json` ergänzt `publication.enabled`, `cache_status`, `rivers`,
`waterbodies`, `catalogue_features`, `tiles`, `estimated_plan_bytes`, `files`
und `phase_seconds`. Die Gewässerzahlen beziehen sich auf den aktuellen Snapshot;
`tiles` zählt die vom Kachelschreiber bestätigten Dateien einschließlich
Browserindex. Bei Treffern sind Phasen leer und die aktuelle Planschätzung null.

## Abnahme und nächster Schritt

Die Integrationssuite vergleicht sämtliche öffentlichen Dateien bytegenau mit
der unabhängigen Python-Veröffentlichung für Q-/R-/W-Identitäten und die
Wasserflächenfälle. Weitere Tests prüfen Treffer, Erstaktivierung, Teilfehler,
leere Auswahl, Datei- und Verzeichnisschäden, beide Journalpositionen, Symlinks,
knappes gemeinsames Budget und Python-Kommandowächter.

Die reale Abnahme und die vollständigen Prüfergebnisse werden unter
`docs/migration-proofs/` gesichert. Daraus folgt kein allgemeiner Performance-
oder RSS-Gewinn und keine vollständige regionale Abnahme.

Es folgen die Einbindung der vorhandenen nativen HTML-/SEO-Stufen und
Webressourcen, ein installiertes natives Laufzeitprofil und die abschließende
regionale Abnahme. Referenzen, Tests, Benchmarks und geeignete Verwaltungs- und
Netzwerkhelfer bleiben bewusst Python.
