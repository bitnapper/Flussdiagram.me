# Langsame Gewässer gezielt messen (#210)

## Reproduzierbare Python-Baseline vor Rust

Mit vorhandenen PBFs und der bestehenden `config/build.local.conf` vom Repository aus:

```sh
.venv/bin/python -m pip install -e '.[dev]'
make benchmark PYTHON=.venv/bin/python \
  ARGS="--work-dir build/benchmarks/python-baseline-20261011"
```

Der neue Messordner darf noch nicht existieren. Bei einem weiteren Vergleich
einen anderen Namen wählen. Ohne `--work-dir` entsteht automatisch ein neuer
Ordner unter `build/benchmarks/`. Es gibt keinen Cleanup und keine Änderung
an `BUILD_OUTPUT`, `dist-germany`, Upload oder PBF-Dateien. Es wird nichts
heruntergeladen. Während der Messung keine PBF-Updates, Paketinstallationen
oder Codeänderungen durchführen.

Standard sind **drei vollständige Läufe für Elbe (`Q1644`), Oker (`Q701512`)
und Mühlengraben (`Q89992007`)** mit Metro-Layout und gleichmäßiger vertikaler
Skalierung. Die PBF-Auswahl und angeforderte Workerzahl stammen aus der lokalen
Konfiguration. Bei drei ausgewählten Gewässern begrenzt der bestehende Build
die tatsächlich verwendeten Worker entsprechend; beide Zahlen stehen im Bericht.
`auto` ist für Vergleichsmessungen nicht zulässig. Mit `ARGS="--jobs 1 ..."`
lässt sich eine feste Zahl ausdrücklich wählen, auch bei `BUILD_JOBS=auto`.
Der gesamte konfigurierte PBF-Extrakt wird weiterhin eingelesen: Die kleinere
Gewässerauswahl macht den PBF-Import und dessen RAM-Bedarf nicht klein.

Jeder Lauf erhält einen eigenen Ordner `run-01`, `run-02`, `run-03` und nutzt
weder `--resume` noch `--incremental`. Einzugsgebietsimporte und zusätzliche
Standalone-SVGs sind für diese Kernmessung ausgeschaltet. Damit ist dies eine
Pipeline-Baseline, keine Messung des vollständigen `scripts/build.sh` mit NLWKN-Import.
Andere Auswahl, Workerzahl oder Optionen erfordern getrennte Vergleichsreihen.

Das kompakte Ergebnis liegt im Beispiel unter:

```text
build/benchmarks/python-baseline-20261011/benchmark.json
```

**Für die nächste Auswertung diese `benchmark.json` bereitstellen**, nicht die
großen Detailmetriken oder alle erzeugten Gewässerdateien. Der Bericht enthält
PBF-SHA256 mit erneuter Prüfung nach den Läufen, den Python-Codefingerprint, tatsächlichen
Paketpfad und Interpreter, Bibliotheksversionen einschließlich PROJ/GEOS,
osmium-Pfad/-Hash, Befehle, Gewässerzahlen, Phasensummen und Einzel-/Medianzeiten.
Das Skript verlangt das Paket aus dem aktuellen Checkout, um versehentliche
Messungen einer alten Installation auszuschließen.

`wall_seconds` misst den gesamten Build-Unterprozess, einschließlich Schreiben
der Abschlussberichte. `median_timings` fasst die vorhandenen Build-Metriken
zusammen. `phase_totals` enthält summierte Workerzeiten und verschachtelte
Modellphasen; weder parallele Workerzeiten noch Eltern-/Kindphasen dürfen zur
Gesamtwandzeit addiert werden. `parent_peak_rss_mib` ist nur der Spitzenwert des
Hauptprozesses, **keine Messung des gesamten RAM aller Worker**. Vollständige
Workerwerte bleiben in den normalen Metrikdateien der einzelnen Läufe.

Die Abschlussphase wird zusätzlich aufgeschlüsselt. Alle folgenden Werte sind
Teil von `finalization_seconds`, keine weiteren addierbaren Hauptphasen:

| Metrik | Gemessener Schritt |
|---|---|
| `cache_state_seconds` | Render-Status und Datei-Prüfsummen; bei Resume entfällt die Arbeit |
| `manifest_seconds` | Manifest erstellen und schreiben |
| `catalogue_geometry_seconds` | Gewässerkatalog mit Geometrien erstellen und schreiben |
| `connected_waterbodies_seconds` | Verbundene stehende Gewässer und deren Diagramme veröffentlichen |
| `web_catalogue_seconds` | Web-Index und Katalogkacheln erstellen und schreiben |
| `web_site_seconds` | Website-Dateien und SEO-Seiten aufbereiten |

Der Benchmark übernimmt diese Werte automatisch in `timings` und
`median_timings`; alte Berichte bleiben lesbar, enthalten aber die neuen Werte
noch nicht. Die Unterzeiten decken die wesentlichen Operationen ab, nicht jeden
Aufwand innerhalb der Abschlussphase. Das anschließende Schreiben der Build-
Reports und Metriken liegt außerhalb von `finalization_seconds`, ist jedoch in
`wall_seconds` des Benchmarks enthalten.

Die Inhaltsprüfung liest die PBFs vor dem ersten Lauf; der Betriebssystem-
Dateicache kann daher bereits warm sein. Der Befehl leert diesen Cache nicht
und misst keinen garantierten Kaltstart. Für Vergleichsreihen dieselben Bedingungen verwenden.

Fehlgeschlagene Builds, wiederverwendete/fehlende Diagramme, geänderte PBFs oder
Python-Quellen sowie unterschiedliche Manifeste, Gewässerzahlen oder Workerzahlen
brechen die Reihe ab. Der Bericht erhält `status: failed`; daraus wird kein
erfolgreicher Median erzeugt. Die bisherigen Ausgaben bleiben zur Diagnose stehen.

Für eine andere Auswahl `--wikidata-id` wiederholen; diese ersetzt die drei
Standardfälle. `--full` wählt alle Gewässer und benötigt entsprechend mehr
Laufzeit und Plattenplatz für drei getrennte Ausgaben. `--runs 1` ist für einen
Probelauf möglich, erfüllt aber noch keinen wiederholten Leistungsvergleich.

Die bereits vorhandenen Messberichte geben eine Orientierung, ersetzen diesen
kontrollierten Vergleich aber nicht. Erst danach lässt sich der tatsächliche
Nutzen einer Rust-Komponente beurteilen.

`build-metrics.json` im Ausgabeordner enthält die Laufzeiten des gesamten Regional-Builds, aufsummierte Phasen und bis zu 100 langsame Gewässer. Die vollständigen Einzelmessungen stehen verlustfrei in `build-metrics-details.json.gz`. Jeder Eintrag enthält `preparation_seconds` sowie `render_seconds`. `render_seconds` schließt Graph, Modellbildung, QA, JSON/GeoJSON und das Web-SVG ein; mit `--standalone-svg` zusätzlich den eigenständigen Export. Neue Builds schreiben zusätzlich `phase_seconds` je Gewässer:

| Feld | Inhalt |
| --- | --- |
| `graph_seconds` | Gewässergraph aufbauen |
| `model_and_qa_seconds` | Hauptlauf, Nebenarme, Ereignisse, OSM-Metadaten und QA |
| `data_export_seconds` | River-JSON und GeoJSON schreiben |
| `svg_seconds` | Web-SVG erstellen |
| `standalone_svg_seconds` | Optionales eigenständiges SVG erstellen (`--standalone-svg`) |

Innerhalb von `model_and_qa_seconds` zeigen `metadata_seconds` und `qa_seconds` die beiden Nacharbeiten. `model_stages_seconds` zerlegt die eigentliche Modellbildung in Relationsindex, Hauptpfad, Wasserflächen/Passagen, Ereignisse/Kreuzungen, Seitennetze, Nebenarm-Klassifikation, Seitenarm-Ereignisse und Quell-/Abschlussverarbeitung. Alle Werte sind Sekunden; die vorhandenen aggregierten Felder bleiben erhalten. Rundung und Logausgabe können kleine Unterschiede zwischen den Summen verursachen.

Der Beispiel-Build für #210 enthielt 1333 Gewässer, lief 3320,551 Sekunden mit 14 Workern und verbrachte 3251,614 Sekunden in der Gewässerphase. Elbe (`Q1644`) benötigte 3174,944 Sekunden `render_seconds` bei 1033,67 MiB Worker-Spitzenwert; Aller (`Q1967803`) und Leine (`Q161051`) je rund 1900 Sekunden. `build-metrics.json` dieses Builds enthält noch keine Phasenwerte innerhalb eines Gewässers. Die Summen einzelner Workerzeiten sind wegen paralleler Ausführung nicht mit der gesamten Laufzeit gleichzusetzen.

Für einen gezielten Vergleich mit demselben PBF und ohne Neubau aller Gewässer:

```sh
flussdiagramme-regional-build \
  --pbf-input /pfad/zum/bisherigen-extrakt.osm.pbf \
  --wikidata-id Q1644 \
  --output /pfad/zu/separatem-profil-build \
  --jobs 1
```

Der Befehl lädt denselben PBF, rendert jedoch nur Elbe und schreibt `build-metrics.json` in den separaten Ausgabeordner. Wenn der ursprüngliche Build mehrere PBFs verwendet hat, müssen alle ursprünglichen `--pbf-input`-Argumente wiederholt werden. Zuerst anhand des größten Modellschritts die Ursache eingrenzen; erst danach den betroffenen Algorithmus optimieren. Die bereits erzeugten SVGs lassen sich ohne erneuten PBF-Durchlauf nur für die SVG-Phase separat analysieren, nicht für die Graph- und Hydrologiephasen.

## Abgebrochenen Regional-Build fortsetzen

Wenn die Diagramme fertig sind, aber die abschließende Erzeugung der Webdateien oder Reports scheitert, kann derselbe Befehl mit `--resume` erneut laufen. Dabei müssen **dieselben PBF-Dateien und Renderoptionen** verwendet werden. Vollständige Fälle (River-JSON, GeoJSON und Web-SVG sowie bei Bedarf eigenständigem SVG) werden geprüft und wiederverwendet; alte `-embedded.svg`-Dateien werden auf den neuen Webnamen umgestellt. Unvollständige Fälle werden gerendert. Die PBFs und strukturelle QA werden erneut eingelesen, Katalog, Manifest, Webdateien, Build-Report und Metriken neu geschrieben. `reused_rivers` in Report und Metriken zählt die übernommenen Fälle. Zeitwerte der übernommenen Gewässer messen nur die Prüfung der Artefakte, nicht die ursprüngliche Renderzeit.

`--resume` nicht nach einem Wechsel des PBF-Datenstands oder der Renderoptionen verwenden: Die bestehenden Diagramme werden nicht gegen den Inhalt der PBFs verglichen. Nach solchen Änderungen ist `--incremental` der inhaltsgeprüfte Wiederverwendungsmodus; ohne beide Optionen baut der Befehl alles neu. Die Modi können nicht kombiniert werden. Details zu Eingabe-, Code- und Artefaktprüfung: [REGIONAL.md](../REGIONAL.md#reusing-output).

## Kompakte Terminalausgabe

Mit `flussdiagramme-regional-build --quiet` erscheint zu Beginn eine Startmeldung; im interaktiven Terminal zeigt ein Spinner die Aktivität und verstrichene Zeit. Bei umgeleiteter Ausgabe gibt es keine laufenden Steuerzeichen. Am Ende folgen die Gesamtlaufzeit, Anzahl verarbeiteter und gerenderter Gewässer, Fehler sowie die fünf langsamsten Fälle. Bei `--resume` kennzeichnet die Zusammenfassung übernommene Diagramme und erklärt deren kurzen Prüfzeiten. Ein vollständiger Abbruch meldet die bis dahin verstrichene Zeit. Die ausführlichen Ergebnisse bleiben in `build-report.json` und `build-metrics.json`.
