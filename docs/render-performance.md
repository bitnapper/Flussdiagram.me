# Langsame Gewässer gezielt messen (#210)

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
riverfahrplan-regional-build \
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

Mit `riverfahrplan-regional-build --quiet` erscheint zu Beginn eine Startmeldung; im interaktiven Terminal zeigt ein Spinner die Aktivität und verstrichene Zeit. Bei umgeleiteter Ausgabe gibt es keine laufenden Steuerzeichen. Am Ende folgen die Gesamtlaufzeit, Anzahl verarbeiteter und gerenderter Gewässer, Fehler sowie die fünf langsamsten Fälle. Bei `--resume` kennzeichnet die Zusammenfassung übernommene Diagramme und erklärt deren kurzen Prüfzeiten. Ein vollständiger Abbruch meldet die bis dahin verstrichene Zeit. Die ausführlichen Ergebnisse bleiben in `build-report.json` und `build-metrics.json`.
