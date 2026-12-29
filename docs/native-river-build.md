# Direkter Rust-Auftrag von PBF zu Gewässerdateien

`flussdiagramme-catalogue-geometry --build-rivers` führt einen Schema-127-Auftrag
direkt aus. Nach Einlesen des JSON-Plans werden PBF-Import, Way-Verknüpfungen,
räumlicher Index, Structural QA, begrenzte Modellbatches, Modell-QA und
JSON-/GeoJSON-/SVG-Erzeugung innerhalb desselben Rust-Prozesses gesteuert.
Es gibt zwischen diesen Stufen keine Python-Aufrufe oder Modellrekonstruktion.
Die bestehenden fachlichen Algorithmen und Dateischreiber werden wiederverwendet.

Dies ist der erste zusammenhängende native Gewässer-Build, noch kein Ersatz für
`flussdiagramme-regional-build`: Das installierte native Laufzeitprofil und die
regionale Integration bleiben weitere Abschlussarbeit. Backend-Standards
und bestehende regionale Aufrufe werden nicht umgestellt.

Die optionale [Gebietszuordnung](native-river-areas.md) ist mit `areas: true`
beziehungsweise `--areas` im Plan-Helfer integriert. Sie wird vor der Veröffentlichung
eines Gewässercheckpoints vollständig in Rust ausgeführt.

Mit `waterbodies: true` beziehungsweise `--waterbodies` ergänzt der Build einen
vollständigen [Wasserflächen-Snapshot](native-river-waterbodies.md) aus den
erfolgreichen Gewässerdateien. Mit `publication: true` beziehungsweise
`--publication` entsteht außerdem der [globale Daten-Snapshot](native-global-publication.md)
mit Manifest, Gesamtkatalog, Browserindex und Kacheln. Der vollständige Webbestand
ist mit der optionalen [Website-Finalisierung](native-website-finalization.md)
über `--website` integriert.

Der [native Profileinstieg](native-runtime-profile.md) bereitet Pläne ohne Python
vor und führt sie mit `--native-build` direkt aus, einschließlich der optionalen
Website. Der bisherige Helfer bleibt als Referenz und für bestehende Abläufe erhalten.

## Aufruf

Der vorhandene Python-Regel-/Layoutvertrag kann einmalig als expliziter Plan
exportiert werden. Python wird für diesen Vorbereitungsschritt verwendet,
anschließend ausschließlich das Rust-Binary:

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input /daten/region.osm.pbf \
  --river-id Q445057 \
  --osmium-command /usr/bin/osmium \
  --output /daten/neuer-rust-build \
  --plan /daten/rust-build-plan.json

./rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --build-rivers < /daten/rust-build-plan.json
```

PBFs und IDs sind wiederholbar; Q-, R- und W-Identitäten sind möglich.
`--workers` begrenzt Modellthreads (1–32), `--batch-size` die gemeinsam gehaltenen
Modelle (1–1024). Standard sind zwei Threads und vier Modelle. Die aus den
PBF-Records abgeleitete Way-Identitätskarte wird nativ für die Modellfinalisierung
gesetzt. Modelle werden nach ihrer Veröffentlichung freigegeben, die Region erst
nach dem letzten Batch.

Der Plan enthält vollständige Modellkonfigurationen, Unicode-Normalisierung,
PBF-Filter, SVG-Layout/CSS und native Bibliothekspfade/-versionen. Er ist an den
Ausführungshost gebunden. Der Executor löst keine Bibliotheken über Python auf;
die aktuell exportierten Pfade können dennoch auf native Bibliotheken aus
Python-Paketen zeigen. Ein installiertes Standardprofil mit eigenständiger
nativer Laufzeitauflösung bleibt eine spätere Aufgabe. Der Plan ist keine neue
stabile öffentliche CLI-Abstraktion für alle bisherigen Optionen.

## Ausgabe und Fehlervertrag

Ohne `incremental` muss der absolute Ausgabeordner neu sein; sein Elternverzeichnis
muss bestehen. Ein vorhandener Ordner wird dann abgewiesen. Die optionale
[native Cache-/Wiederaufnahme](native-river-cache.md) übernimmt ausschließlich
Ausgaben mit nativem Besitzmarker und prüft Inhalt und Konfiguration.
Der Helfer überschreibt ebenfalls keinen vorhandenen Plan.

* Erfolgreiche Gewässer erzeugen `rivers/ID/river.json`, `river.geojson` und
  `river.svg`. Die Namen gehören zum neuen Gewässer-Buildvertrag.
* `build-report.json` und die JSON-Antwort auf stdout enthalten Schema 127,
  die geordnete Auftragsliste, Status, Fehlerphase, QA, Dateigrößen/SHA-256,
  kompakte Gewässerfakten, Batches, Phasenzeiten und die abschließenden
  Retained-Zähler. Der Bericht ist kein regionaler Schema-2-Build-Report.
* Modellfehler stoppen weitere Gewässer nicht. Scheitert eine Veröffentlichung,
  wird ihr Staging verworfen; es entsteht kein halbes veröffentlichtes Gewässer.
  Bei einem Ersatz bleiben die bisherigen Dateien erhalten. Erfolgreiche andere
  Gewässer bleiben ebenfalls erhalten.
* Dateien und Cachezustand werden zunächst im Staging erstellt und gemeinsam
  je Gewässer veröffentlicht. Bestätigte Gewässer sind sofort wiederaufnehmbar.
  Fortschritts- und Abschlussbericht werden atomar ersetzt. Dies ist keine
  atomare Umschaltung eines vorhandenen regionalen Webbestands.
* Bei behandelten fatalen Fehlern bleiben bestehende oder bereits bestätigte
  Ausgaben erhalten. Ein neuer Ordner ohne bestätigtes Gewässer wird entfernt.
  Retained-Region, Indizes und Modelle gehören dem Auftrag; bei normalem Abschluss sind die berichteten Zähler null.
* Exit 0: alle Gewässer erfolgreich; Exit 2: vollständiger Bericht mit einzelnen
  Gewässerfehlern; Exit 1: strukturell ungültiger Plan oder fataler Fehler, Fehlermeldung auf
  stderr. Ungültige fachliche Modell-/Rendereroptionen können als Fehler der
  einzelnen Gewässer erscheinen. Ein Existenzkonflikt führt nie zur Übernahme
  fremder Ausgaben.

`retained_limit_bytes` begrenzt die bestehenden Schätzungen für gehaltene
Datensätze, Modelle und Indizes, nicht den gesamten Prozess-RSS. Standard sind
6.144 MiB. `file_limit_bytes` begrenzt vorbereitete Dateien und die vor Freigabe
geprüften Ausgabedateien (Standard 512 MiB je Datei). Es ist kein Heap-Limit
für die interne Serialisierung. Das Verzeichnis enthält nach Erfolg keine
internen Record-/Metadatendateien oder Stagingreste.

Das optionale Planfeld `publication_limit_bytes` legt eine eigene Grenze
für `site/catalogue.geojson`, `site/manifest.json` und `waterbodies/index.json`
sowie die HTML-Gesamtausgabe fest (HTML höchstens 8 GiB). Fehlt das Feld,
gelten für die Dateien weiterhin `file_limit_bytes` und für die HTML-Summe
512 MiB. Die Inventarisierung prüft dieselben Dateigrenzen auch bei
Wiederverwendung. Einzelne Flussdateien behalten ihre bisherige Grenze.

Der Objektindex verarbeitet die Manifesteinträge nacheinander. Nur die für
die sortierte HTML-Ausgabe benötigten Felder werden gesammelt. Speicher für
Sortierung, Seiten und Sitemap wächst weiterhin mit der Anzahl der Gewässer.

## Abnahme

Die [Prüfnachweise](migration-proofs/native-river-build-validation-20261020.json)
belegen 40 neue Integrationstests, 12.386 Tests der vollständigen Python-Suite
(498,72 s), 89 Rust-Tests, Rustfmt, Clippy mit `-D warnings`, Release-Build und
Installationstest des Wheels. Alle 473 getrackten Dateien unter `src/`, `rust/`,
`scripts/` und `tests/` entsprechen vor und nach dem realen Lauf dem unveränderten
Implementierungscommit
`6dc43b12215fb7f60f3b7095c910fc0c60e88342`.

Die [reale 32-Gewässer-Abnahme](migration-proofs/native-river-build-20261020.json)
verwendet denselben gepinnten Niedersachsen-PBF und dieselbe gemischte Q-/R-/W-
Auswahl wie die vorherigen Abnahmen. Alle 96 Gewässerdateien sind bytegleich zum
bestehenden nativen Modell-/Python-Veröffentlichungsweg; 383 Modell- und sieben
Structural-QA-Befunde sind einschließlich ihrer Details identisch. Alle
abschließenden Retained-Zähler sind null. Plan, Eingabe-/Binary-Hashes,
Originalbericht und Dateihashes sind gespeichert. Rohbericht, Plan und
Referenzzeilen sind verlustfrei komprimiert und per SHA-256 gebunden; das
[ausgeführte Prüfskript](migration-proofs/native-river-build-20261020.py) ist archiviert.

Synthetische Tests vergleichen acht Referenzfälle seriell und parallel, alle
Layout-/Skalenkombinationen sowie mehrere PBFs. Sie prüfen fehlerhafte
Zwischenaufträge, ungültige Pläne, bestehenden Ausgabebestand, knappes
Retained-Budget, Dateigrenzen und das Entfernen bereits geschriebener Teil-Dateien.
Die native Ausführung ist mit gesperrten Python-Kommandos im PATH geprüft.

Die protokollierten Einzelzeiten (57,72 s nativer Prozess, 70,69 s Referenzablauf)
sind **kein kontrollierter Performancevergleich**: Es gibt nur einen Lauf je
Variante, unterschiedliche Koordinations-/Messgrenzen und keinen vollständigen
regionalen Webbuild. Ein allgemeiner Gesamtzeit- oder RAM-Gewinn wird daraus
nicht abgeleitet.

Die [native Cache-/Wiederaufnahmesteuerung](native-river-cache.md) ist ergänzt.
Die nächste Abschlussarbeit ist die übrige regionale Finalisierung. Weitere isolierte
Performanceoptimierungen sind dafür keine Voraussetzung. Python-Referenz,
Compare, Tests und geeignete Verwaltungshelfer bleiben erhalten.
