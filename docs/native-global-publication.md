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
flussdiagramme-catalogue-geometry --build-rivers < /daten/plan.json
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

Ohne weitere Option ist dies ein Datenbestand. Die optionale
[Website-Finalisierung](native-website-finalization.md) ergänzt mit `--website`
HTML, Webressourcen, Objektindex, SEO-Seiten und Sitemaps im selben Snapshot.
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
`tiles` zählt die Kacheldateien; der Browserindex wird separat mit
veröffentlicht. Bei Treffern sind Phasen leer und die aktuelle Planschätzung null.

## Abnahme und nächster Schritt

Die Integrationssuite vergleicht sämtliche öffentlichen Dateien bytegenau mit
der unabhängigen Python-Veröffentlichung für Q-/R-/W-Identitäten und die
Wasserflächenfälle. Weitere Tests prüfen Treffer, Erstaktivierung, Teilfehler,
leere Auswahl, Datei- und Verzeichnisschäden, beide Journalpositionen, Symlinks,
knappes gemeinsames Budget und Python-Kommandowächter.

Geprüft sind 12.635 Python-Tests einschließlich 89 neuer Integrationsfälle,
91 Rust-Tests, Rustfmt, Clippy mit `-D warnings`, Release-Build und der
Wheel-Installationstest. [Vollständiger Prüfstand](migration-proofs/native-global-publication-validation-20261020.json).

Die [reale Abnahme](migration-proofs/native-global-publication-20261020.json)
verwendet den fixierten Niedersachsen-PBF und dieselben 32 Gewässer wie die
Wasserflächen-Abnahme. Der Bestand umfasst 620 öffentliche Dateien,
12.205 Katalogfeatures (12.085 Fließgewässer und 120 Wasserflächen) und
161 Kacheln.

| Lauf | Nativer Prozess | Ergebnis |
| --- | --- | --- |
| Frischer Ausgabecache | 81,49 s | 32 Flüsse, 120 Wasserflächen und globaler Datenbestand |
| Vollständiger Treffer | 13,55 s | 32 Gewässertreffer, Wasserflächen und globale Daten wiederverwendet |
| Beschädigter Browserindex | 17,60 s | Gesamter Daten-Snapshot identisch wiederhergestellt; keine neuen Flussmodelle |

64 Fluss-JSON-/GeoJSON-Dateien und alle 361 Dateien des Wasserflächen-Snapshots
sind bytegleich zur vorherigen realen Abnahme. Die Fluss-SVGs wechseln bewusst
in den eingebetteten Modus. Modell- und Structural-QA bleiben vollständig gleich;
alle abschließenden Retained-Zähler sind null. PBF, Worker, osmium und 481
getrackte Quell-/Testdateien werden vor und nach jeder Phase geprüft. Pläne,
Originalberichte und Dateihashes sind im Nachweis gesichert. Das ausführbare
[Prüfskript](../scripts/check-native-global-publication.py) bleibt bewusst Python.

Der Referenzlauf übernimmt die 96 bestätigten Flussdateien als Eingaben und
berechnet Manifest, vollständigen Katalog, Wasserflächen, Browserindex und
Kacheln unabhängig in Python. Alle 620 öffentlichen Dateien stimmen bytegenau
mit diesem Referenzbestand überein. Der genaue Vergleichsumfang steht im Nachweis.
Die Einzelzeiten sind kein kontrollierter Sprach-/Backendvergleich. Daraus
folgt kein allgemeiner Performance- oder RSS-Gewinn und keine vollständige
regionale Abnahme.

Die [Website-Finalisierung](native-website-finalization.md) ist optional integriert.
Es folgen ein installiertes natives Laufzeitprofil, die regionale Integration und
die abschließende regionale Abnahme. Referenzen, Tests, Benchmarks und geeignete Verwaltungs- und
Netzwerkhelfer bleiben bewusst Python.
