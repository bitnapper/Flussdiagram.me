# Bestehende Nebenflüsse nach Wikidata exportieren

Der lokale Export prüft die aktuellen Wikidata-Aussagen für **einen Hauptfluss** und seine direkten Nebenflüsse aus `river.json`. Beide Gewässer benötigen vorhandene eindeutige Q-IDs. Er erstellt keine Items und schreibt nichts nach Wikidata.

Nach `pip install -e '.[dev]'`:

```sh
riverfahrplan-wikidata-tributaries-export \
  --river-json dist-germany/rivers/Q701512/river.json \
  --quickstatements oker-tributaries.qs \
  --review oker-tributaries-review.md \
  --diagram-retrieved 2026-09-29 \
  --osm-retrieved 2026-09-28
```

Die Beispieldaten ersetzen: `--osm-retrieved` ist das tatsächliche Abrufdatum der verwendeten OSM-Daten/PBF, nicht das Exportdatum. `--diagram-retrieved` ist das Datum, an dem das veröffentlichte Diagramm geprüft wurde; es muss zum verwendeten River-JSON passen. Bei fehlenden Datumsangaben werden die betreffenden Aussagen nur zur Prüfung vorgeschlagen. Die Datumskorrektheit und Übereinstimmung des veröffentlichten Diagramms kann das Skript nicht selbst nachweisen. `--site-url` verwendet dieselbe öffentliche Basis-URL wie die Website-Generierung; Standard ist `https://flussdiagram.me/`. Optional begrenzt `--maxlag` die erlaubte Wikidata-Serververzögerung.

Vor einem Import die Prüfliste und QuickStatements ansehen. Bei API-Fehlern werden die Ausgabedateien nicht ersetzt. Keine Veränderungen an Graph, Renderer oder Build nötig.

- Hauptfluss: `P974` → Nebenfluss, mit `P2148` (Mündungskilometer in km) und `P3871` (linkes/rechtes Ufer, stromabwärts gesehen). Quelle: Hauptflussdiagramm mit `#wikidata=Q…`, Prüfdatum `P813`.
- Nebenfluss: `P403` → Hauptfluss, mit `P625` als **Qualifikator** für den Anschluss. Quelle: OpenStreetMap (`P248=Q936`), URL und Kennung des verbindenden Nodes (`P11693`), Abrufdatum `P813`. Keine allgemeine Koordinate für das Gewässeritem.

Die Entfernung übernimmt ausschließlich `junction_km` aus der Hauptlaufberechnung und wird auf 0,001 km gerundet. Dies ist eine aus OSM abgeleitete Entfernung, keine amtliche Stationierung. Der Abgleich akzeptiert Kilometer sowie Meter mit maximal 0,0005 km Abweichung; Koordinaten werden auf der Erde mit 0,0000001 Grad Toleranz verglichen. Bei Hauptlauf-/Richtungsfehlern oder Anschluss-QA werden Kilometer und Seite zur Prüfung zurückgestellt.

Vorhandene passende Aussagen mit passenden Qualifikatoren erzeugen keinen erneuten Import. Eine fehlende Gegenrichtung wird unabhängig ergänzt. Bei vorhandenen Aussagen mit fehlenden oder widersprüchlichen Qualifikatoren nennt die Prüfliste Sollwerte und Statement-ID für die manuelle Ergänzung; der Export erzeugt hierfür keine doppelte Aussage. Bestehende Quellen werden nicht verändert oder automatisch ergänzt. Abweichende Mündungsgewässer, verworfene/mehrfache Aussagen, fehlende/umgeleitete Items, unklare Identitäten und mehrere Anschlüsse benötigen manuelle Prüfung. Seitenarme, Transfers und Kreuzungen bleiben ausgeschlossen.

Nach einem Import den Export erneut ausführen: Der Abgleich erfolgt gegen den aktuellen Wikidata-Stand. Eine alte QuickStatements-Datei nicht wiederholt importieren.
