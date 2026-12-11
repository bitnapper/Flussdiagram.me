# Nebenflüsse nach Wikidata exportieren

Der lokale Export prüft die aktuellen Wikidata-Aussagen für **einen Hauptfluss** und seine direkten Nebenflüsse aus `river.json`. Für bestehende Aussagen benötigt der Export eindeutige Q-IDs. Fehlende direkte Zuflüsse des ausgewählten Gewässers erscheinen in der Prüfliste. Mit `--confirm-missing` kommen freigegebene Neuanlagen in dieselbe QuickStatements-Datei. Der Export schreibt nichts nach Wikidata.

Nach `pip install -e '.[dev]'`:

```sh
riverfahrplan-wikidata-tributaries-export Q701512
```

Vom Projektverzeichnis aus liest der Kurzaufruf `BUILD_OUTPUT` aus
`config/build.local.conf`. Mit `RIVERFAHRPLAN_CONFIG` lässt sich eine andere
Build-Konfiguration wählen. Für native Builds wird der veröffentlichte
`site/`-Ordner automatisch erkannt. Die QID wird über `manifest.json`
aufgelöst. Standardausgaben im Arbeitsverzeichnis sind
`Q701512-system.qs` und `Q701512-system-review.md`. Die Optionen
`--dist`, `--quickstatements` und `--review` überschreiben die Vorgaben.
Aufrufe mit `--river-json` und expliziten Ausgabepfaden bleiben gültig.

`P813` verwendet standardmäßig das Datum der Exporterzeugung. Es ist weder PBF-Download- noch PBF-Datenstanddatum. Bei Bedarf können `--diagram-retrieved YYYY-MM-DD` und `--osm-retrieved YYYY-MM-DD` die beiden Quellendaten ausdrücklich überschreiben. Die Zuordnung zur öffentlichen Diagrammquelle setzt voraus, dass das veröffentlichte Diagramm zum verwendeten River-JSON passt; das Skript kann diese Übereinstimmung nicht selbst nachweisen. `--site-url` verwendet dieselbe öffentliche Basis-URL wie die Website-Generierung; Standard ist `https://flussdiagram.me/`. Optional begrenzt `--maxlag` die erlaubte Wikidata-Serververzögerung.

Vor einem Import die Prüfliste und QuickStatements ansehen. Bei API-Fehlern werden die Ausgabedateien nicht ersetzt. Keine Veränderungen an Graph, Renderer oder Build nötig; vorhandene River-JSON-Dateien reichen für einen neuen Export.

- Hauptfluss: `P974` → Nebenfluss.
- Nebenfluss: `P403` → Hauptfluss.
- Nur die Mündungsaussage (`P403`) erhält `P625` als Koordinate des Zusammenflusses. Die Nebenflussaussage (`P974`) erhält keine Koordinaten. Nur `P974` erhält `P2148` (Entfernung des Anschlusses von der Mündung des **aufnehmenden Hauptflusses**). Beide Richtungen erhalten `P3871` (linkes/rechtes Ufer des Hauptflusses, stromabwärts gesehen). Es wird keine allgemeine Koordinate am Gewässeritem hinzugefügt.
- Beide Richtungen erhalten zwei getrennte Quellengruppen: Hauptflussdiagramm mit `#wikidata=Q…` und `P813`; sowie OpenStreetMap (`P248=Q936`), Kennung des verbindenden Nodes (`P11693`), ohne zusätzliche Node-URL und `P813`. Die QuickStatements-Ausgabe schreibt für jede Quellengruppe eine eigene Befehlszeile mit derselben Aussage. OSM und flussdiagram.me stehen niemals gemeinsam in einer Befehlszeile. Die bisherige `!S…`-Trennung wird nicht mehr verwendet.

Die Entfernung übernimmt ausschließlich `junction_km` aus der Hauptlaufberechnung und wird auf 0,01 km gerundet. Dies ist eine aus OSM abgeleitete Entfernung, keine amtliche Stationierung. Die QuickStatements-Einheit lautet beispielsweise `+6.63U828224`, **ohne Q hinter U**. Der Abgleich akzeptiert Kilometer sowie Meter mit maximal 0,005 km Abweichung; Koordinaten werden auf der Erde mit 0,0000001 Grad Toleranz verglichen. Bei Hauptlauf-/Richtungsfehlern oder Anschluss-QA werden Kilometer und Seite zur Prüfung zurückgestellt. Eine eindeutige Rückverknüpfung mit gültigem Anschlussnode und gültigen Koordinaten kann weiterhin ohne diese unsicheren Qualifikatoren exportiert werden; die Prüfliste nennt die ausgelassenen Angaben.

Vorhandene eindeutige passende Aussagen werden um fehlende Qualifikatoren und Quellen ergänzt. Bereits passende Qualifikatoren werden nicht nochmals exportiert, auch nicht bei äquivalenten Meterangaben. Eine vollständige Quellengruppe mit einem gültigen früheren Tagesdatum genügt; der Export fügt nicht bei jedem neuen Exportdatum dieselbe Quelle erneut hinzu. Quellenmerkmale müssen innerhalb einer gemeinsamen Quellengruppe vorhanden sein. Bestehende Quellen bleiben erhalten.

Eine fehlende Gegenrichtung wird unabhängig ergänzt. Abweichende Qualifikatoren oder Mündungsgewässer, verworfene/mehrfache Aussagen, fehlende/umgeleitete Items, unklare Identitäten und mehrere Anschlüsse benötigen manuelle Prüfung. Die Prüfliste nennt Sollwerte, Quellen und bei widersprüchlichen Qualifikatoren die Statement-ID. Es werden keine Aussagen oder Qualifikatoren gelöscht oder ersetzt. Seitenarme, Transfers und Kreuzungen bleiben ausgeschlossen.

Der Export verwendet die [dokumentierte QuickStatements-V1-Befehlssyntax für QuickStatements V2](https://www.wikidata.org/wiki/Help:QuickStatements). QuickStatements ergänzt bei passendem Hauptwert Qualifikatoren und Quellen an der vorhandenen Aussage. Nach einem Import den Export erneut ausführen: Der Abgleich erfolgt gegen den aktuellen Wikidata-Stand. Eine alte QuickStatements-Datei nicht wiederholt importieren.

## Rekursiver Export eines Flusssystems

```sh
riverfahrplan-wikidata-tributaries-export Q701512 --recursive
```

Beim Aufruf mit `--river-json` gehört ein explizites `--dist` zur Rekursion. Der Export lädt für jedes direkte Nebengewässer dessen eigenes lokales River-JSON und folgt anschließend dessen direkten Nebenflüssen. Die Angaben kommen immer aus dem Modell des unmittelbar aufnehmenden Gewässers: Die Entfernung eines Zuflusses zur Ecker wird beispielsweise entlang der Ecker bis zu deren Mündung gemessen, nicht entlang der Oker. Alle gewählten Modelle benötigen keinen erneuten Build; der Export verwendet die vorhandenen Dateien.

Der Katalog in `manifest.json` liefert die Artefaktpfade. Fehlt ein Manifest oder ein Eintrag, wird der normale Pfad `rivers/<Kennung>/river.json` versucht. Nicht vorhandene, nicht lesbare oder widersprüchlich zugeordnete Modelle erscheinen in der gemeinsamen Prüfliste; die übrigen vorhandenen Modelle werden weiter geprüft. Aufnehmende Gewässer ohne Wikidata-ID erzeugen keine Aussagen, ihre lokal verfügbaren Nebenflussmodelle werden dennoch weiter untersucht. Wie bisher benötigt der Startfluss eine gültige Wikidata-ID. Stehende Wasserflächen, Seitenarme, Transfers und Kreuzungen werden nicht rekursiv als Nebenflüsse verfolgt.

Besuchte Kennungen begrenzen die Traversierung auch bei Zyklen und Mehrfachverweisen. Identische QuickStatements-Zeilen werden nur einmal ausgegeben. Zeigen die geladenen Modelle denselben Nebenfluss an mehreren unterschiedlichen aufnehmenden Flüssen, werden seine Anschlussaussagen in beiden Richtungen zur Prüfung zurückgestellt. Der Export erstellt keine neuen Wikidata-Items und schreibt nichts nach Wikidata.

Die Wikidata-IDs der geladenen Modelle und ihrer direkten Nebenflüsse werden gesammelt über den vorhandenen, gebündelten API-Abruf geprüft. Ein API-Fehler ersetzt die bisherigen Ausgaben nicht. Die Ausgabe enthält eine gemeinsame QuickStatements-Datei und eine Prüfliste mit dem jeweils aufnehmenden Fluss im Gewässernamen; die Konsole nennt die Anzahl geprüfter Modelle. Ohne die neuen Optionen bleibt der Einzelgewässer-Export erhalten.

## Fehlende Zuflüsse für die Anlage auswählen

```sh
riverfahrplan-wikidata-tributaries-export Q701512 --dist dist-dach
riverfahrplan-wikidata-tributaries-export Q701512 --dist dist-dach \
  --confirm-missing relation/123456 --quickstatements zufluesse.qs
```

Der erste Aufruf erzeugt eine Prüfliste. Bestehende Aussagen und freigegebene Neuanlagen werden im zweiten Aufruf gemeinsam exportiert. Bei `--recursive` bezieht sich die Freigabe auf direkte Zuflüsse des ausgewählten Gewässers. Suche den Zufluss in Wikidata,
auch unter alternativen Namen, und prüfe Mündungsgewässer und Lage.
Ersetze dann `relation/123456` durch die geprüfte OSM-Relation oder verwende
`way/ID`. Wiederhole die Option für weitere geprüfte Zuflüsse.
Der Export fragt verknüpfte OSM-Relationen (`P402`) und Wege (`P10689`)
in Wikidata ab. Vorhandene Treffer werden mit Q-ID
in der Prüfliste ausgegeben und blockieren die Anlage. Die Datei enthält QuickStatements
zur Prüfung und anschließenden Ausführung in Wikidata.

## Stehende Gewässer und OSM-Relationen

Auch `riverfahrplan-wikidata-import Q701512` kann das lokale Modell über die
QID laden und schreibt standardmäßig `Q701512-import.json`. QuickStatements
werden bei Angabe von `--quickstatements-output DATEI` zusätzlich erzeugt.

Beide Werkzeuge akzeptieren auch ein `waterbody.json`. Die vorhandenen Diagramm-Anschlüsse und die lokalen Modelle der verbundenen Flüsse werden geprüft; ein neuer PBF-Build ist dafür nicht erforderlich. Bei älteren Dateien ohne Anschlüsse zuerst `riverfahrplan-web-assets dist-germany --waterbody-diagrams` ausführen. Das Build-Verzeichnis wird aus dem üblichen Artefaktpfad ermittelt; bei abweichender Ablage `--dist dist-germany` angeben.

```sh
riverfahrplan-wikidata-tributaries-export \
  --river-json dist-germany/waterbodies/Q277889/waterbody.json \
  --quickstatements eckertalsperre.qs \
  --review eckertalsperre-review.md

riverfahrplan-wikidata-import \
  dist-germany/waterbodies/Q277889/waterbody.json \
  --output eckertalsperre-import.json \
  --quickstatements-output eckertalsperre-import.qs
```

Der erste Export ergänzt bestehende Items: `P200` (Zuflüsse) am stehenden Gewässer und `P403` am Zufluss nur dann, wenn dessen lokales Mündungsgewässer tatsächlich diese Wasserfläche ist. Ein durchfließender Fluss kann als Zufluss erscheinen, erhält aber keine neue Mündung im See. Koordinaten stehen ausschließlich an der Mündungsaussage; Kilometer und Uferseite werden für stehende Gewässer nicht erfunden. Unklare Richtungen, fehlende oder fehlerhafte Zuflussmodelle und mehrfach verbundene Zuflüsse erscheinen zur manuellen Prüfung. Mit `--recursive --dist dist-germany` kann der erste Export auch die Nebenflüsse dieser Zuflüsse verfolgen.

Der zweite Export erstellt Vorschläge für Zuflüsse ohne Wikidata-Item, einschließlich der bisherigen Duplikatprüfung. Neue Items bleiben in QuickStatements standardmäßig gesperrt; `--allow-unverified-new-items` darf erst nach Prüfung der Vorschläge verwendet werden. Für durchfließende Gewässer ohne belegte Mündung in der Wasserfläche wird kein neues Item vorgeschlagen.

Beide Werkzeuge prüfen zusätzlich `P402` für das betrachtete Gewässer und dessen direkte Zuflüsse, auch bei Fließgewässern. Eine eindeutige OSM-Relation wird mit OSM-Quelle und Exportdatum ergänzt, wenn `P402` fehlt. Bereits passende Werte bleiben erhalten. Abweichende, unbekannte oder verworfene Werte sowie mehrere mögliche Relationen werden nur gemeldet. OSM-Ways werden nicht als Relationen ausgegeben. Im JSON-Importvorschlag stehen diese Ergänzungen unter `existing_item_quickstatements` und die Prüfung unter `relation_review`; sie sind unabhängig von der Freigabe zur Erstellung neuer Items.

Alle Ausgaben bleiben lokale Vorschläge. Keines der Werkzeuge schreibt unmittelbar nach Wikidata. Nach einem Import erneut exportieren und gegen den aktuellen Wikidata-Stand prüfen.

Kilometerwerte für Länge (P2043) und Entfernung von der Mündung (P2148) werden in QuickStatements mit zwei Dezimalstellen ausgegeben. Vorhandene Importvorschläge werden beim Serialisieren ebenfalls gerundet; Meterwerte dieser beiden Eigenschaften werden dabei in Kilometer umgerechnet. Die interne Hauptpfadberechnung und Koordinaten werden nicht gerundet. Es werden keine zusätzlichen Längenaussagen ohne vorhandenen Vorschlag erfunden.

## Korrektur vertauschter orografischer Seiten

Die interne Astseite `branch.side` bezieht sich auf die Reihenfolge des
Hauptpfads. Die produktiven Builder speichern diesen von der Mündung zur Quelle,
also stromaufwärts. Beim Wikidata-Export wird diese Seite nun in die orografische
Seite (stromabwärts gesehen) umgerechnet. Das gilt für `P974` und `P403` sowie
Vorschläge für neue Gewässer. Die SVG-Seiten und gespeicherten Modelle bleiben
unverändert. Bei nicht prüfbarer Pfadrichtung wird kein `P3871` ausgegeben.

Vor dem Fix erzeugte QuickStatements-Dateien nicht weiter importieren. Ein
Rust-Neubuild oder erneuter PBF-Build ist dafür nicht erforderlich: den Export
mit den vorhandenen `river.json`-Dateien erneut ausführen. Mit `--recursive`
werden auch lokal vorhandene Nebenflussmodelle geprüft.

Bereits übernommene Seitenfehler erscheinen in der Prüfliste mit vorhandenem
und erwartetem Ufer (links/rechts, stromabwärts) und einem Link auf die konkrete
Wikidata-Aussage. Den betroffenen `P3871`-Qualifikator dort nach Prüfung ersetzen,
nicht die ganze Aussage löschen und nicht einen zweiten Seitenwert hinzufügen.
Andere Qualifikatoren und Quellen erhalten. Anschließend den Export erneut
aufrufen; korrigierte Seiten dürfen nicht erneut als Konflikt erscheinen.
Der Export schreibt selbst nicht nach Wikidata und überschreibt keine
konkurrierenden Angaben automatisch. Ohne die betroffenen Modelle und aktuellen
Wikidata-Aussagen ist keine vollständige Liste bereits importierter Fehler möglich.

## Quell- und Mündungshöhen

Der Export ergänzt `P2044` (Meter) an einer eindeutigen bestehenden Quell-
oder Mündungsaussage (`P885` bzw. `P403`). Die Höhe stammt aus `ele` am
jeweiligen OSM-Endknoten des gespeicherten Gewässermodells. Am Quellknoten
muss zusätzlich `natural=spring` stehen. Als Beleg dienen OpenStreetMap
(`P248`), die Knoten-ID (`P11693`) und das
Abrufdatum (`P813`, über `--osm-retrieved` steuerbar).
Abweichende vorhandene Höhen und mehrdeutige Aussagen kommen in die Prüfliste.
