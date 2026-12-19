# Verbundene Wasserflächen und saisonale Bilder

Der regionale Build veröffentlicht nach den Flussdiagrammen zusätzlich Detailansichten für verbundene Seen, Teiche, Stauseen und Becken. Diese stehen in Suche und Kartenkatalog zur Auswahl. Ein Fluss verlinkt seine verbundenen Wasserflächen; deren Detailansichten verlinken die verfügbaren Fließgewässer zurück. Ein Kreisdiagramm zeigt die belegten Anschlüsse; ein künstlicher Hauptlauf oder eine Kilometerachse für den See wird nicht erzeugt.

Erfasst werden geschlossene OSM-Ways sowie vollständige Wasserflächen-Multipolygone (`natural=water`, unterstützte `water=*`-Werte; außerdem `landuse=reservoir`). Flussflächen (`water=river`/`waterway=riverbank`) gehören nicht dazu. Die Verbindung muss zu einem erfolgreich dargestellten Gewässer im aktuellen Katalog bestehen: eine tatsächlich durch die Wasserfläche verlaufende Linie oder ein gemeinsamer OSM-Knoten an der Wasserfläche. Geometrische Nachbarschaft und bloße punktförmige Randberührung ohne gemeinsamen Knoten reichen nicht. Inseln/Innenringe bleiben ausgespart. Unvollständige oder ungültige Flächengeometrien werden nicht als geschlossene Wasserfläche ausgegeben.

Eine räumliche Vorauswahl über den Fließgewässerkatalog begrenzt die genaue Geometrieprüfung. Der zusätzliche Abschlussschritt wird als `connected_waterbodies_seconds` gemessen; `build-report.json` enthält `connected_waterbodies.published`. Der Deutschland-Laufzeit- und Speicherbedarf dieser Erweiterung muss im realen Build geprüft werden. Hauptpfad, Kilometerberechnung und bestehende Flussdiagramme bleiben unverändert. Einzugsgebietsexporte bearbeiten weiterhin nur Fließgewässer.

Die Artefakte liegen unter `waterbodies/<Kennung>/waterbody.json`, `<Kennung>.geojson` und `<Kennung>.svg`. Sie erscheinen als `entity_kind=waterbody` in Manifest und kompaktem Web-Index, mit `detail_available=true` und `diagram_available=true`. Der Web-Index enthält für neue Wasserflächen zusätzlich die SVG-Verfügbarkeit; alte Detailansichten ohne dieses Feld bleiben nutzbar. OSM-Objekte ohne Wikidata behalten eine Kennung nach Relation oder Way (`R…`/`W…`). Identische Namen werden nicht zusammengefasst; dieselbe Wikidata-Identität fasst mehrere zugehörige Wasserflächen geometrisch zusammen. Die bestehenden Hash-Links mit `wikidata=` und `osm=` funktionieren weiterhin.

## Metriken und Bilder

Die Oberfläche zeigt eine aus der vorhandenen OSM-Geometrie geodätisch berechnete **Wasserfläche**. Dies ist eine geometrische Berechnung, keine amtliche Messung. Wikidata-Flächen (`P2046`) und -Volumina (`P2234`) stehen getrennt davon in der vorhandenen Metadatenansicht. Fehlende Volumina werden nicht aus Fläche oder anderen Annahmen berechnet. Ohne Wikidata bleiben OSM-Fläche, Identität, Karte und Verbindungen verfügbar.

Wikidata-Bilder werden beim Öffnen der Ansicht live geladen. `P5252` (Winteransicht) hat im meteorologischen Winter Vorrang vor `P18`: Dezember bis Februar auf der Nordhalbkugel, Juni bis August auf der Südhalbkugel. Maßgeblich ist die Lage des ausgewählten Gewässers, nicht die Lage des Besuchers; der Monat stammt aus dessen Browserzeit. In den Tropen (zwischen den Wendekreisen) oder bei unbekannter Lage wird keine Winterumschaltung angenommen. Wenn keine Winteransicht angegeben oder die Commons-Datei nicht verfügbar ist, wird das normale Bild versucht. Commons-Bildnachweis, Lizenz und Bildunterschrift nutzen die vorhandene Verarbeitung. Ein neuer Build zum Jahreszeitenwechsel ist nicht erforderlich.

Unbenannte Wasserflächen erscheinen im Flussdiagramm als Ereignispunkte. Bei einem modellierten Abschnitt von mindestens 250 Metern und ausreichend Platz im Diagramm markieren zwei Punkte die Grenzen. Quell- und Mündungsgewässer erhalten einen Punkt am jeweiligen Flussende. Gewässertyp und OSM-Identität sind am Symbol abrufbar. Abzweige bleiben an ihren modellierten Anschlüssen.

Die Webseite verknüpft dargestellte Wasserflächen beim Laden des SVG anhand ihrer OSM-Identität mit dem aktuellen Katalog. Das gilt auch für gecachte Diagramme und Wasserflächen ohne Wikidata-ID. Nur eindeutig im Katalog vorhandene Wasserflächen werden verlinkt; fehlende oder mehrdeutige Einträge bleiben normale Diagrammobjekte.

## Geometriediagnosen

Warnungen bei der Polygonbildung werden mit OSM-Objekttyp, ID, Name und Meldung unter `connected_waterbodies.geometry_findings` im Build-Report gesammelt. Der Abschluss nennt die Anzahl veröffentlichter Wasserflächen und Geometriehinweise. Eine Warnung allein verwirft keine gültige Geometrie; die bestehende Gültigkeitsprüfung bleibt maßgeblich. GEOS-Fehler und nicht endliche Koordinaten führen zum Überspringen des betroffenen Objekts, ohne andere Wasserflächen abzubrechen. Der Report ermöglicht die gezielte Prüfung der Quelldaten; er beweist nicht, dass jede Polygonwarnung einen Mappingfehler bezeichnet.

Die Kartenübersicht prüft sowohl Linien als auch Polygon-/MultiPolygon-Wasserflächen auf Überschneidung mit dem sichtbaren Ausschnitt. Eine vollständig hineingezoomte Wasserfläche bleibt sichtbar und auswählbar; ein Ausschnitt vollständig innerhalb eines Innenrings (Insel) zählt nicht als Wasserfläche. Die Suche verwendet weiterhin den vollständigen Web-Index unabhängig vom Kartenzoom.

## Kreisdiagramme

Der regionale Build erzeugt die Kreisdiagramme im Abschlussschritt automatisch, auch bei einem inkrementellen Lauf mit wiederverwendeten Flussartefakten. Gleichmäßig verteilte Anschlüsse stehen senkrecht zur Kreislinie. Anschlüsse derselben äußeren Uferlinie folgen im Uhrzeigersinn ihrer Uferreihenfolge. Winkel und Anschlusslängen sind schematisch. Bei Überlappungen mit der Uferlinie, unklarer Position oder mehreren getrennten Ufern weist das Diagramm auf die ungeklärte Reihenfolge hin. Es gibt keinen Nordpfeil. Chevrons zeigen nur belegte Fließrichtungen. An den Anschlussenden stehen die Gewässernamen. Die Richtungsangabe steht im Tooltip. Bei größerem Abstand verbindet eine gerade Hilfslinie das Anschlussende mit dem Namen. Name, OSM-Wasserfläche und Gewässertyp stehen im Kreis. Das eingebettete SVG enthält keine zusätzliche Überschrift, keinen Untertitel und keine Legende oder Auswahlbegründung. Bei `--standalone-svg` erzeugt der regionale Build optional ein `<Kennung>-standalone.svg` mit Überschrift; die Webansicht bleibt kompakt. Die Anschlüsse verlinken ihre im Katalog verfügbaren Gewässeransichten, einschließlich Kennungen ohne Wikidata.

Oben steht ein belegter Zufluss. Bei mehreren Zuflüssen erhält der eindeutige Zufluss des durchfließenden Hauptgewässers Vorrang. Ansonsten beginnt das Diagramm beim nördlichsten belegten Zufluss. Fehlt ein solcher, ist der nördlichste Anschluss der Startpunkt. Diese beiden Layoutpositionen drücken keine hydrologische Rangfolge aus.

Ein einzelner belegter Abfluss wird als Hauptabfluss geführt. Bei mehreren Abflüssen wird nur dann ein Hauptabfluss gewählt, wenn genau ein Gewässer sowohl einen belegten Zufluss als auch genau einen belegten Abfluss besitzt. Beispiel Oderteich: Oder als durchfließendes Gewässer, Rehberger Graben und Alte Ausflut als weitere Abflüsse. Die Auswahl wird in `waterbody.json` unter `diagram.primary_selection` dokumentiert; sie nutzt weder Länge noch Namensähnlichkeit. Bei Mehrdeutigkeit wird der Kreis ohne Hauptlauf-Zuordnung erzeugt.

Blau kennzeichnet den Hauptlauf, Grün weitere Zuflüsse, Ocker weitere Abflüsse. Ungeklärte Anschlüsse sind grau gestrichelt und ohne Chevrons. Dafür werden gerichtete Hauptlauf-Geometrien (`coordinate_order=source_to_mouth`) und die vorhandenen Quell-/Mündungs-Wasserflächenbelege geprüft. Richtungs-QA verhindert erfundene Pfeile. Eine belegte Katalogverbindung über einen Nebenlauf bleibt sichtbar, erhält ohne gerichteten Anschlussbeleg jedoch keine angenommene Richtung. Die JSON-Daten halten Ports, Richtungsbelege und fehlende Flussartefakte fest. Die Farbänderung bestehender Flussdiagramme ist ein separater Schritt.

Eckertalsperre mit Ecker als Hauptlauf und den beiden Peseke-Zuflüssen:

![Kreisdiagramm der Eckertalsperre](previews/eckertalsperre-radial.png)

### Vorhandenen Build ergänzen

Nach Übernahme der Änderung und Aktualisierung der Installation:

```sh
git pull
python3 -m pip install -e '.[dev]'
flussdiagramme-web-assets dist-germany --waterbody-diagrams
```

Der Aufruf verwendet den Rust-Worker aus `BUILD_RUST_COMMAND` (Umgebungsvariable)
oder standardmäßig `rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry`.
`--rust-command` überschreibt den Pfad.

Dieser Aufruf liest vorhandene Wasserflächen-, Fluss-JSONs und GeoJSONs, erzeugt nur die Kreis-SVGs und aktualisiert Wasserflächendaten, Manifest, Katalog, Web-Index und Website. Es werden keine PBFs geladen und keine Fluss-SVGs neu gerendert. Die Katalogkacheln werden beim Aktualisieren des Webkatalogs ebenfalls abgeglichen. Anschließend den Output wie gewohnt hochladen. `flussdiagramme-web-assets dist-germany` ohne die Option bleibt ein Website-Update ohne Diagrammerzeugung.

## Faktenabgleich stehender Gewässer

Die Website lädt beim Öffnen zusätzlich Inbetriebnahme (`P729`), Entstehung/Erbauung (`P571`), Höhe über Meer (`P2044`), Länge (`P2043`), Volumen (`P2234`), Schutzkategorie (`P1435`), Betreiber (`P137`) sowie OSM-Relation (`P402`) beziehungsweise OSM-Way (`P10689`) aus Wikidata. Die Tabelle stellt diese Angaben den vorhandenen Tags der Hauptobjekte gegenüber, mit Links zu den jeweiligen OSM-Objekten und Wikidata-Einträgen. Zurückgewiesene Statements und unbekannte Werte werden nicht als gültige Angaben verwendet. Eine gültige P402-Relation hat Vorrang; nur ohne diese wird P10689 verglichen. Der Abgleich ist lesend und erzeugt keine Wikidata-Änderungen.

- `start_date` kann Eröffnung oder Fertigstellung bedeuten. Es wird als möglicher Bezug für P729/P571 gezeigt, aber nie automatisch als identisches Ereignis bestätigt. `construction_date` und `year_of_construction` werden zusätzlich bei P571 berücksichtigt. `opening_date` bezeichnet normalerweise ein erwartetes künftiges Datum und wird nicht als bereits erfolgte Inbetriebnahme genutzt. Datumsgenauigkeit und Kalender bleiben sichtbar; abweichende Werte erhalten einen konkreten Hinweis.
- `ele`, `length` und `volume` werden mit expliziten Einheiten beziehungsweise ihren OSM-Standardeinheiten verglichen. Nicht unterstützte Einheiten bleiben sichtbar. Unterschiedliche Werte mehrerer OSM-Objekte werden als nicht eindeutig vergleichbar gemeldet. Bei Höhen ist zusätzlich der Höhenbezug/Wasserstand zu prüfen. Eine Seelänge wird nicht aus Uferumfang oder Flusspfad berechnet. Für Fließgewässer bleibt P2043 mit der vorhandenen Hauptpfadlänge im Faktenabgleich.
- `capacity` wird beim Volumen als vorhandene OSM-Angabe gezeigt, aber nicht als gemessenes Wasservolumen bestätigt.
- Betreiber werden über `operator:wikidata` verglichen; bloße Namensähnlichkeit von `operator` bestätigt keine Identität.
- `heritage`, `heritage:operator`, `heritage:ref`, `protection_title` und `protect_class` stehen neben P1435. Die verschiedenen Schutzsysteme und die Zugehörigkeit zu einem Schutzgebiet werden nicht automatisch gleichgesetzt.

Diese Erweiterung benötigt keinen neuen Datenbuild. Nach Aktualisierung des Codes reicht `flussdiagramme-web-assets dist-germany` und der gewohnte Upload. Die OSM-Tags stammen weiterhin aus dem bestehenden Build; Änderungen am Mapping benötigen aktualisierte PBF-/Build-Daten.

Tag-Semantik: [start_date](https://wiki.openstreetmap.org/wiki/Key:start_date), [opening_date](https://wiki.openstreetmap.org/wiki/Key:opening_date), [OSM-Einheiten](https://wiki.openstreetmap.org/wiki/Map_Features/Units). Die Wikidata-Empfehlung zur bevorzugten Relation steht bei [P10689](https://www.wikidata.org/wiki/Property:P10689).
