# Langsame Gewässer gezielt messen (#210)

`build-metrics.json` im Ausgabeordner enthält die Laufzeiten des gesamten Regional-Builds und für jedes Gewässer `preparation_seconds` sowie `render_seconds`. `render_seconds` schließt Graph, Modellbildung, QA, JSON/GeoJSON und beide SVG-Versionen ein. Neue Builds schreiben zusätzlich `phase_seconds` je Gewässer:

| Feld | Inhalt |
| --- | --- |
| `graph_seconds` | Gewässergraph aufbauen |
| `model_and_qa_seconds` | Hauptlauf, Nebenarme, Ereignisse, OSM-Metadaten und QA |
| `data_export_seconds` | River-JSON und GeoJSON schreiben |
| `svg_seconds` | Eigenständiges SVG erstellen |
| `embedded_svg_seconds` | Eingebettetes SVG erstellen |

Der Beispiel-Build für #210 enthielt 1333 Gewässer, lief 3320,551 Sekunden mit 14 Workern und verbrachte 3251,614 Sekunden in der Gewässerphase. Elbe (`Q1644`) benötigte 3174,944 Sekunden `render_seconds` bei 1033,67 MiB Worker-Spitzenwert; Aller (`Q1967803`) und Leine (`Q161051`) je rund 1900 Sekunden. `build-metrics.json` dieses Builds enthält noch keine Phasenwerte innerhalb eines Gewässers. Die Summen einzelner Workerzeiten sind wegen paralleler Ausführung nicht mit der gesamten Laufzeit gleichzusetzen.

Für einen gezielten Vergleich mit demselben PBF und ohne Neubau aller Gewässer:

```sh
riverfahrplan-regional-build \
  --pbf-input /pfad/zum/bisherigen-extrakt.osm.pbf \
  --wikidata-id Q1644 \
  --output /pfad/zu/separatem-profil-build \
  --jobs 1
```

Der Befehl lädt denselben PBF, rendert jedoch nur Elbe und schreibt `build-metrics.json` in den separaten Ausgabeordner. Er kann für dieses Gewässer entsprechend lange dauern. Zuerst anhand des größten `phase_seconds`-Werts die Ursache eingrenzen; erst danach den betroffenen Algorithmus optimieren. Die bereits erzeugten SVGs lassen sich ohne erneuten PBF-Durchlauf nur für die SVG-Phase separat analysieren, nicht für die Graph- und Hydrologiephasen.
