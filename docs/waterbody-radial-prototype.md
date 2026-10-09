# Radiales Anschlussdiagramm für stehende Gewässer

Die ursprüngliche Entwurfsvorschau zeigt den Oderteich als Kreis, mit dem ausdrücklich ausgewählten Oder-Abfluss bei 12 Uhr. Alle Anschlüsse sind gleichmäßig rund um den Kreis verteilt und stehen senkrecht zur Kreislinie ab. Die relative Reihenfolge folgt der Uferlage, die Winkel und Längen sind rein schematisch. Ein Nordpfeil entfällt. Labels bleiben waagerecht außerhalb der Wasserfläche.

![Oderteich: radiales Anschlussdiagramm](previews/oderteich-radial.png)

Blau kennzeichnet den Hauptlauf (beide Oder-Anschlüsse und Kreisrand), Grün weitere Zuflüsse und Ocker weitere Abflüsse. Diese drei Rollen können später als gemeinsames Farbschema für Flussdiagramme dienen; deren Farben werden in diesem Prototyp noch nicht umgestellt. Chevrons zeigen die Fließrichtung. Jeder Anschluss im SVG ist mit seiner Gewässeransicht verlinkt. Der Kreis zeigt Name, OSM-Wasserfläche und Gewässertyp; es gibt keine Kilometerachse. Die Vorschau unterstützt helle und dunkle Darstellung.

## Belegte Anschlüsse

Die Eingaben wurden am 09.10.2026 aus den veröffentlichten JSON-/GeoJSON-Artefakten von flussdiagram.me gelesen. Die kompakte Fixture bewahrt Kennung, Anschlusskoordinate, Richtung und Art des Belegs. Vier Zuflüsse: Oder, Rotenbeek, Hühnerbrühe-Graben und Königsköpfer Graben. Drei Abflüsse: Oder, Rehberger Graben und Alte Ausflut. Die Oder ist ein durchfließendes Gewässer und besitzt deshalb zwei eigenständige Anschlüsse. Der primäre Abfluss ist in der Entwurfs-Fixture ausdrücklich `Q445057`. Im Build ergibt sich die Oder aus dem einzigen belegten durchfließenden Gewässer; Länge und Namen bestimmen die Auswahl nicht.

`connection_ports` prüft Schnitte eines ausdrücklich als `source_to_mouth` geordneten Hauptlaufs mit der Wasserflächengrenze. Innere und äußere Punkte vor/nach dem Schnitt unterscheiden Eintritt und Austritt. Am Start/Ende auf der Grenzlinie dient eine passende `source_waterbody`-/`mouth_receiver`-Identität als Richtungsbeleg. Ohne gerichtete Geometrie, bei Hauptlauf-Richtungs-QA oder bei unbelegten Randkontakten bleibt die Richtung ungeklärt. Das ist ein erster Adapter für diese veröffentlichten Modellgeometrien, keine vollständige Anschlussanalyse aller OSM-Fälle.

## Vorschau erneut erzeugen

```sh
PYTHONPATH=src python3 scripts/preview-waterbody-radial.py \
  --input tests/fixtures/oderteich_radial_connections.json \
  --output docs/previews/oderteich-radial.svg
```

Die PNG-Datei ist nur eine Dokumentationsvorschau. Das SVG besitzt echte Links und systemabhängige Farben. Die Tests prüfen getrennte Ports eines durchfließenden Gewässers, belegte Grenz-Endpunkte, ungeklärte Richtung, Richtungs-QA und sieben Anschlüsse mit expliziter primärer Auswahl sowie gleichmäßige, radiale Anschlüsse und getrennte Farbrollen.

## Integration

Der Renderer wird inzwischen im regionalen Build für verbundene stehende Gewässer verwendet. Die ursprüngliche Oderteich-Fixture bleibt eine reproduzierbare Entwurfsvorschau. Automatische Hauptabfluss-Auswahl, mehrdeutige Anschlüsse und die Ergänzung bestehender Builds sind in [Verbundene Wasserflächen](connected-waterbodies.md#kreisdiagramme) dokumentiert. Labels werden bei langen Namen umgebrochen und je Seite vertikal auseinandergerückt; die Wasserwegsegmente bleiben gleichmäßig und radial. Große Anschlusszahlen vergrößern den Kreis und den SVG-Ausschnitt.
