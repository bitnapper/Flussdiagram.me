# Bestehende Nebenflüsse nach Wikidata exportieren

Der lokale Export prüft die aktuellen Wikidata-Aussagen für **einen Hauptfluss** und seine direkten Nebenflüsse aus `river.json`. Beide Gewässer benötigen vorhandene eindeutige Q-IDs. Er erstellt keine Items und schreibt nichts nach Wikidata.

Nach `pip install -e '.[dev]'`:

```sh
riverfahrplan-wikidata-tributaries-export \
  --river-json dist-germany/rivers/Q701512/river.json \
  --quickstatements oker-tributaries.qs \
  --review oker-tributaries-review.md
```

`P813` verwendet standardmäßig das Datum der Exporterzeugung. Es ist weder PBF-Download- noch PBF-Datenstanddatum. Bei Bedarf können `--diagram-retrieved YYYY-MM-DD` und `--osm-retrieved YYYY-MM-DD` die beiden Quellendaten ausdrücklich überschreiben. Die Zuordnung zur öffentlichen Diagrammquelle setzt voraus, dass das veröffentlichte Diagramm zum verwendeten River-JSON passt; das Skript kann diese Übereinstimmung nicht selbst nachweisen. `--site-url` verwendet dieselbe öffentliche Basis-URL wie die Website-Generierung; Standard ist `https://flussdiagram.me/`. Optional begrenzt `--maxlag` die erlaubte Wikidata-Serververzögerung.

Vor einem Import die Prüfliste und QuickStatements ansehen. Bei API-Fehlern werden die Ausgabedateien nicht ersetzt. Keine Veränderungen an Graph, Renderer oder Build nötig; vorhandene River-JSON-Dateien reichen für einen neuen Export.

- Hauptfluss: `P974` → Nebenfluss.
- Nebenfluss: `P403` → Hauptfluss.
- Nur die Mündungsaussage (`P403`) erhält `P625` als Koordinate des Zusammenflusses. Die Nebenflussaussage (`P974`) erhält keine Koordinaten. Beide Richtungen erhalten `P2148` (Entfernung des Anschlusses von der Mündung des **aufnehmenden Hauptflusses**) und `P3871` (linkes/rechtes Ufer des Hauptflusses, stromabwärts gesehen). Es wird keine allgemeine Koordinate am Gewässeritem hinzugefügt.
- Beide Richtungen erhalten zwei getrennte Quellengruppen: Hauptflussdiagramm mit `#wikidata=Q…` und `P813`; sowie OpenStreetMap (`P248=Q936`), Kennung des verbindenden Nodes (`P11693`), ohne zusätzliche Node-URL und `P813`. Die QuickStatements-Ausgabe trennt die Gruppen mit `!S…`.

Die Entfernung übernimmt ausschließlich `junction_km` aus der Hauptlaufberechnung und wird auf 0,001 km gerundet. Dies ist eine aus OSM abgeleitete Entfernung, keine amtliche Stationierung. Die QuickStatements-Einheit lautet beispielsweise `+6.634U828224`, **ohne Q hinter U**. Der Abgleich akzeptiert Kilometer sowie Meter mit maximal 0,0005 km Abweichung; Koordinaten werden auf der Erde mit 0,0000001 Grad Toleranz verglichen. Bei Hauptlauf-/Richtungsfehlern oder Anschluss-QA werden Kilometer und Seite zur Prüfung zurückgestellt. Eine eindeutige Rückverknüpfung mit gültigem Anschlussnode und gültigen Koordinaten kann weiterhin ohne diese unsicheren Qualifikatoren exportiert werden; die Prüfliste nennt die ausgelassenen Angaben.

Vorhandene eindeutige passende Aussagen werden um fehlende Qualifikatoren und Quellen ergänzt. Bereits passende Qualifikatoren werden nicht nochmals exportiert, auch nicht bei äquivalenten Meterangaben. Eine vollständige Quellengruppe mit einem gültigen früheren Tagesdatum genügt; der Export fügt nicht bei jedem neuen Exportdatum dieselbe Quelle erneut hinzu. Quellenmerkmale müssen innerhalb einer gemeinsamen Quellengruppe vorhanden sein. Bestehende Quellen bleiben erhalten.

Eine fehlende Gegenrichtung wird unabhängig ergänzt. Abweichende Qualifikatoren oder Mündungsgewässer, verworfene/mehrfache Aussagen, fehlende/umgeleitete Items, unklare Identitäten und mehrere Anschlüsse benötigen manuelle Prüfung. Die Prüfliste nennt Sollwerte, Quellen und bei widersprüchlichen Qualifikatoren die Statement-ID. Es werden keine Aussagen oder Qualifikatoren gelöscht oder ersetzt. Seitenarme, Transfers und Kreuzungen bleiben ausgeschlossen.

Der Export verwendet die [dokumentierte QuickStatements-V1-Befehlssyntax für QuickStatements V2](https://www.wikidata.org/wiki/Help:QuickStatements). QuickStatements ergänzt bei passendem Hauptwert Qualifikatoren und Quellen an der vorhandenen Aussage. Nach einem Import den Export erneut ausführen: Der Abgleich erfolgt gegen den aktuellen Wikidata-Stand. Eine alte QuickStatements-Datei nicht wiederholt importieren.

## Rekursiver Export eines Flusssystems

```sh
riverfahrplan-wikidata-tributaries-export \
  --river-json dist-germany/rivers/Q701512/river.json \
  --dist dist-germany \
  --recursive \
  --quickstatements oker-system.qs \
  --review oker-system-review.md
```

`--recursive` und `--dist` gehören zusammen. Der Export lädt für jedes direkte Nebengewässer dessen eigenes lokales River-JSON und folgt anschließend dessen direkten Nebenflüssen. Die Angaben kommen immer aus dem Modell des unmittelbar aufnehmenden Gewässers: Die Entfernung eines Zuflusses zur Ecker wird beispielsweise entlang der Ecker bis zu deren Mündung gemessen, nicht entlang der Oker. Alle gewählten Modelle benötigen keinen erneuten Build; der Export verwendet die vorhandenen Dateien.

Der Katalog in `manifest.json` liefert die Artefaktpfade. Fehlt ein Manifest oder ein Eintrag, wird der normale Pfad `rivers/<Kennung>/river.json` versucht. Nicht vorhandene, nicht lesbare oder widersprüchlich zugeordnete Modelle erscheinen in der gemeinsamen Prüfliste; die übrigen vorhandenen Modelle werden weiter geprüft. Aufnehmende Gewässer ohne Wikidata-ID erzeugen keine Aussagen, ihre lokal verfügbaren Nebenflussmodelle werden dennoch weiter untersucht. Wie bisher benötigt der Startfluss eine gültige Wikidata-ID. Stehende Wasserflächen, Seitenarme, Transfers und Kreuzungen werden nicht rekursiv als Nebenflüsse verfolgt.

Besuchte Kennungen begrenzen die Traversierung auch bei Zyklen und Mehrfachverweisen. Identische QuickStatements-Zeilen werden nur einmal ausgegeben. Zeigen die geladenen Modelle denselben Nebenfluss an mehreren unterschiedlichen aufnehmenden Flüssen, werden seine Anschlussaussagen in beiden Richtungen zur Prüfung zurückgestellt. Der Export erstellt keine neuen Wikidata-Items und schreibt nichts nach Wikidata.

Die Wikidata-IDs der geladenen Modelle und ihrer direkten Nebenflüsse werden gesammelt über den vorhandenen, gebündelten API-Abruf geprüft. Ein API-Fehler ersetzt die bisherigen Ausgaben nicht. Die Ausgabe enthält eine gemeinsame QuickStatements-Datei und eine Prüfliste mit dem jeweils aufnehmenden Fluss im Gewässernamen; die Konsole nennt die Anzahl geprüfter Modelle. Ohne die neuen Optionen bleibt der Einzelgewässer-Export erhalten.
