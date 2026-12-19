# Nebenflüsse nach Wikidata exportieren

Der lokale Export prüft die aktuellen Wikidata-Aussagen für **einen Hauptfluss** und seine direkten Nebenflüsse aus `river.json`. Für bestehende Aussagen benötigt der Export eindeutige Q-IDs. Fehlende direkte Zuflüsse des ausgewählten Gewässers erscheinen in der Prüfliste. Mit `--confirm-missing` kommen freigegebene Neuanlagen in dieselbe QuickStatements-Datei. Der Export schreibt nichts nach Wikidata.

Nach `pip install -e '.[dev]'`:

```sh
flussdiagramme-wikidata-tributaries-export Q701512
```

Vom Projektverzeichnis aus liest der Kurzaufruf `BUILD_OUTPUT` aus
`config/build.local.conf`. Mit `FLUSSDIAGRAMME_CONFIG` lässt sich eine andere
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
flussdiagramme-wikidata-tributaries-export Q701512 --recursive
```

Beim Aufruf mit `--river-json` gehört ein explizites `--dist` zur Rekursion. Der Export lädt für jedes direkte Nebengewässer dessen eigenes lokales River-JSON und folgt anschließend dessen direkten Nebenflüssen. Die Angaben kommen immer aus dem Modell des unmittelbar aufnehmenden Gewässers: Die Entfernung eines Zuflusses zur Ecker wird beispielsweise entlang der Ecker bis zu deren Mündung gemessen, nicht entlang der Oker. Alle gewählten Modelle benötigen keinen erneuten Build; der Export verwendet die vorhandenen Dateien.

Der Katalog in `manifest.json` liefert die Artefaktpfade. Fehlt ein Manifest oder ein Eintrag, wird der normale Pfad `rivers/<Kennung>/river.json` versucht. Nicht vorhandene, nicht lesbare oder widersprüchlich zugeordnete Modelle erscheinen in der gemeinsamen Prüfliste; die übrigen vorhandenen Modelle werden weiter geprüft. Aufnehmende Gewässer ohne Wikidata-ID erzeugen keine Aussagen, ihre lokal verfügbaren Nebenflussmodelle werden dennoch weiter untersucht. Wie bisher benötigt der Startfluss eine gültige Wikidata-ID. Stehende Wasserflächen, Seitenarme, Transfers und Kreuzungen werden nicht rekursiv als Nebenflüsse verfolgt.

Besuchte Kennungen begrenzen die Traversierung auch bei Zyklen und Mehrfachverweisen. Identische QuickStatements-Zeilen werden nur einmal ausgegeben. Zeigen die geladenen Modelle denselben Nebenfluss an mehreren unterschiedlichen aufnehmenden Flüssen, werden seine Anschlussaussagen in beiden Richtungen zur Prüfung zurückgestellt. Der Export erstellt keine neuen Wikidata-Items und schreibt nichts nach Wikidata.

Die Wikidata-IDs der geladenen Modelle und ihrer direkten Nebenflüsse werden gesammelt über den vorhandenen, gebündelten API-Abruf geprüft. Ein API-Fehler ersetzt die bisherigen Ausgaben nicht. Die Ausgabe enthält eine gemeinsame QuickStatements-Datei und eine Prüfliste mit dem jeweils aufnehmenden Fluss im Gewässernamen; die Konsole nennt die Anzahl geprüfter Modelle. Ohne die neuen Optionen bleibt der Einzelgewässer-Export erhalten.

## Fehlendes Wikidata-Tag in OSM prüfen

Der reguläre Export sucht für Anschlüsse ohne Wikidata-Verknüpfung nach der
exakten OSM-Relations-ID (`P402`) oder bei einem Gewässer aus einem einzigen
Weg nach dessen ID (`P10689`). Ein einzelner Treffer erscheint in der Prüfliste
mit QID, OSM-Link und dem Vorschlag, nach Prüfung `wikidata=Q…` in OSM zu
ergänzen. Mehrere Treffer bleiben zur manuellen Zuordnung offen. Für die
Rückwärtssuche ist `--confirm-missing` nicht nötig.

## Fehlende Beschreibungen (Deutsch und Englisch)

Bei eindeutigen direkten Nebenflüssen ergänzt der Export die fehlenden
Wikidata-Beschreibungen (`Dde` und `Den`) unabhängig voneinander. Vorhandene
Beschreibungen und Labels bleiben unverändert. Bestätigte Neuanlagen erhalten
beide Beschreibungen direkt im CREATE-Block.

Die Seite entspricht der orografischen Seite in Fließrichtung, nicht der
Seite in der SVG-Darstellung. Beispiele: `linker Nebenfluss des Rheins`,
`rechter Nebenfluss der Oder`, `left tributary of the Rhine`. Ist die Seite
nicht eindeutig, entfällt sie; bei widersprüchlicher Mündung oder Richtungs-QA
werden keine Beschreibungen für vorhandene Items ergänzt.
Für das deutsche Genus werden explizit deutschsprachige P5185-Aussagen,
eine kleine Namensliste und eindeutige Grundwörter (z. B. Bach, Graben, Wasser)
verwendet. Bei unbekanntem Genus oder unsicherer Flexion wird `Nebenfluss von NAME`
verwendet, anstatt einen Artikel zu raten. Englisch nutzt das englische Label
des aufnehmenden Gewässers, falls vorhanden, andernfalls den lokalen Namen.
Es werden keine Genus-Aussagen nach Wikidata exportiert.

## Fehlende Zuflüsse für die Anlage auswählen

```sh
flussdiagramme-wikidata-tributaries-export Q1974915 --dist dist-dach --confirm-missing
```

Eine Neuanlage setzt einen eindeutigen `name=*`-Wert direkt an der OSM-Relation
oder am OSM-Weg des Zuflusses voraus. Ersatzbeschriftungen aus dem Diagramm
und Alternativnamen reichen dafür nicht aus.

Ohne OSM-ID hinter `--confirm-missing` schreibt der Befehl vorhandene
Ergänzungen und alle anlegbaren direkten Zuflüsse ohne Wikidata-ID in
`Q1974915-system.qs`. Vorhandene Wikidata-Verknüpfungen zu OSM-Relationen
(`P402`) und Wegen (`P10689`) blockieren eine Neuanlage und erscheinen
mit Q-ID in der Prüfliste. Prüfe vor dem Import auch mögliche Dubletten ohne
OSM-Verknüpfung anhand von Name, Lage und Mündungsgewässer.

Der Export kann **Staat (P17)** bei bestätigten Neuanlagen und bei bereits
über eine QID verknüpften Zuflüssen ergänzen. Dafür muss der nachgewiesene
Mündungspunkt im Inneren eines OSM-Verwaltungsgebiets liegen. Der Staat ergibt
sich aus der OSM-Staatsgrenze mit Wikidata-Kennung oder aus den aktuellen
Wikidata-Aussagen der zutreffenden Verwaltungsgebiete. Fehlt dort die
Staatsangabe, kann die Prüfung einer eindeutigen Folge übergeordneter
Verwaltungsgebiete (P131) folgen.
Die Aussage belegt das Land an der Mündung. Weitere Länder am Oberlauf können
bei grenzüberschreitenden Flüssen hinzukommen.

Der Beleg enthält OpenStreetMap (P248), die Relations-ID des Verwaltungsgebiets
(P402) und das Abrufdatum (P813). Bei einem passenden vorhandenen Staat ergänzt
der Export nur einen fehlenden Beleg. Derselbe Beleg wird auch nach einem
erneuten Export mit neuerem Abrufdatum nicht wieder vorgeschlagen. Abweichende
oder mehrdeutige Aussagen erscheinen zur Prüfung.

Für einen natürlichen, eindeutig belegten Zufluss kann die Neuanlage das
**Einzugsgebiet (P4614)** des aufnehmenden Gewässers übernehmen. Die einzige
Quelle dafür ist **abgeleitet von (P3452)** mit der QID des aufnehmenden
Gewässers. Voraussetzung ist dessen eindeutige Wikidata-Aussage zum Einzugsgebiet.
Ein kartierter Durchlass oder ein im Hauptlauf eindeutig überbrückter
OSM-Abschnitt kann dabei Teil der natürlichen Verbindung sein. Die Prüfliste
nennt bei Neuanlagen den Grund, falls Staat oder Einzugsgebiet fehlt.

Wenn für einen neuen Zufluss ein eigenes River-JSON im Build vorliegt und
dessen Mündung mit dem Anschluss übereinstimmt, kann der Export weitere
Angaben übernehmen. Ein eindeutig gespeicherter `natural=spring`-Knoten
liefert Quellkoordinaten aus dem zugehörigen GeoJSON und die Quellhöhe aus
`ele=*`. Die Mündungshöhe aus `ele=*` steht als Qualifikator am
Mündungsgewässer. Die Länge eines vollständigen Hauptlaufs erhält einen
Beleg auf Flussdiagram.me.

Eine amtliche Gewässerkennzahl (P3866) kann aus dem örtlichen
Einzugsgebietsbericht oder dem Einzugsgebietsindex ergänzt werden, wenn die
vorhandene GKZ-Prüfung genau den betroffenen OSM-Eintrag bestätigt und
Wikidata die Kennzahl keinem anderen Item zuordnet.

Für eine gezielte Auswahl ist `--confirm-missing relation/ID` oder
`--confirm-missing way/ID` weiterhin möglich und wiederholbar.
Auch bei `--recursive` gilt die Freigabe für direkte Zuflüsse des
ausgewählten Gewässers.

## Durchflossene Gewässer

Der Export ergänzt **durchflossenes Gewässer (P469)** für im Hauptlauf
erkannte Durchflüsse mit eindeutiger Wikidata-ID der Wasserfläche. Reine
Quell- und Mündungsgewässer bleiben bei ihren jeweiligen Eigenschaften.
Fehlende Kennungen und geometrische Widersprüche landen in der Prüfliste.

Der Fluss erhält zwei getrennte Belege. Flussdiagram.me wird mit der QID des
Flusses im Link und dem Abrufdatum angegeben. Der OSM-Beleg nennt OpenStreetMap,
die Wege-ID (P10689) oder Relations-ID (P402) der Wasserfläche und das
Abrufdatum. Bei erneuten Exporten werden passende Belege wiedererkannt.

## Stehende Gewässer und OSM-Relationen

Für stehende Gewässer funktioniert derselbe Export über die QID oder über
`--river-json` mit einem gespeicherten `waterbody.json`.

```sh
flussdiagramme-wikidata-tributaries-export Q277889 --dist dist-dach \
  --quickstatements eckertalsperre.qs --review eckertalsperre-review.md
```

Der Export schlägt `P200` für Zuflüsse und `P201` für Abflüsse am stehenden
Gewässer vor. Ein nachgewiesener Durchfluss kann beide Aussagen für denselben
Fluss erzeugen. Das gilt auch beim Export des Flusses. Jede Aussage erhält
einen Link zum Flussdiagramm mit der QID des Flusses und einen separaten
OSM-Beleg mit der Relations- oder Wege-ID der Wasserfläche. Beide Belege
enthalten ein Abrufdatum. Eine auf der jeweiligen Aussage vorhandene Quelle
von Flussdiagram.me oder OpenStreetMap wird wiederverwendet.

Die Mündungsaussage `P403` und Neuanlagen erfordern, dass der Zufluss im Modell
nachweislich in der Wasserfläche endet. Koordinaten stehen an der
Mündungsaussage. Kilometer und Uferseite entfallen für stehende Gewässer.
Unklare Anschlüsse erscheinen zur manuellen Prüfung.

Der Export prüft außerdem `P402` für das ausgewählte Gewässer und direkte
Zuflüsse. Bei ausgewählten und durchflossenen Wasserflächen ergänzt er die
Kennung direkt am Wikidata-Item der Wasserfläche. Eine OSM-Relation (`P402`)
hat Vorrang. Besteht die Wasserfläche laut Modell aus einem einzigen OSM-Weg
und ist keine Relation bekannt, schlägt der Export `P10689` vor. Eindeutige
fehlende Werte erhalten OSM-Quelle und Abrufdatum. Widersprüche und mehrere
mögliche Kennungen erscheinen in der Prüfliste.

## Ausführlicher JSON-Vorschlag und Kompatibilität

`flussdiagramme-wikidata-import Q701512` bleibt für bestehende Aufrufe und
einen detaillierten JSON-Vorschlag mit OSM-Objekten, Tags und einzelnen
Operationen verfügbar. Standardausgabe ist `Q701512-import.json`.
Optional kann `--quickstatements-output DATEI` eine QS-Datei erzeugen.
`--confirm-missing` nutzt dieselbe Dublettenprüfung wie der Zufluss-Export.
Der ältere Schalter `--allow-unverified-new-items` gibt Vorschläge ohne diese
Live-Prüfung frei. Für neue Aufrufe ist der Zufluss-Export der gemeinsame
Einstieg für Änderungen und Neuanlagen.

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
