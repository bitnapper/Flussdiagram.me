# Gewässerkennungen

Kennungen bleiben Textwerte, damit führende Nullen erhalten bleiben. Die Quelle und das Kennungsschema bestimmen, welche Werte sich vergleichen lassen. Ein OSM-Tag kann an einer Gewässerrelation oder an einem Weg des Hauptlaufs stehen.

## Unterstützte Kennungen

| Kennung | OpenStreetMap | Wikidata | Verwendung |
| --- | --- | --- | --- |
| LAWA-Gewässerkennzahl (Deutschland) | `ref:fgkz` (Beispiel unten) | [P3866](https://www.wikidata.org/wiki/Property:P3866) | Gewässerdaten, Faktenabgleich und [LAWA-Export](wikidata-gkz.md) |
| GEWISS (Schweiz) | [`ref:gewiss`](https://wiki.openstreetmap.org/wiki/Key:ref:gewiss) | Keine Zuordnung im Projekt | Gewässerdaten, Debug-Modus und CSV |
| Gewässerlaufnummer GWLNR (Schweiz) | [`ref:gwlnr`](https://wiki.openstreetmap.org/wiki/Key:ref:gwlnr) | Keine Zuordnung im Projekt | Gewässerdaten, Debug-Modus und CSV |
| DIBAVOD-ID (Tschechien) | [`dibavod:id`](https://wiki.openstreetmap.org/wiki/Key:dibavod:id) | [P7227](https://www.wikidata.org/wiki/Property:P7227) | Gewässerdaten mit Quellenangabe, Abgleich im Debug-Modus und CSV |

Die allgemeine Wikidata-Eigenschaft [P1183](https://www.wikidata.org/wiki/Property:P1183) erscheint bei vorhandenen Werten in den Gewässerdaten. Aus ihr leitet das Projekt keine GEWISS- oder GWLNR-Zuordnung ab.

## Flüsse mit Kennung in beiden Quellen

| Fluss | Schema | OSM-Wert und Objekt | Wikidata-Wert und Aussage |
| --- | --- | --- | --- |
| Radau | LAWA | [`48218` · Relation 2419151](https://www.openstreetmap.org/relation/2419151) | [`48218` · Q2125403/P3866](https://www.wikidata.org/wiki/Q2125403#P3866) |
| Ilse (zur Oker) | LAWA | [`4824` · Relation 3812312](https://www.openstreetmap.org/relation/3812312) | [`4824` · Q451537/P3866](https://www.wikidata.org/wiki/Q451537#P3866) |
| Bečva | DIBAVOD | [`405600000100` · Weg 81900888](https://www.openstreetmap.org/way/81900888) | [`405600000100.0` · Q854608/P7227](https://www.wikidata.org/wiki/Q854608#P7227) |
| Úhlava (Angel) | DIBAVOD | [`132140000100` · Weg 81478611](https://www.openstreetmap.org/way/81478611) | [`132140000100.0` · Q45248/P7227](https://www.wikidata.org/wiki/Q45248#P7227) |
| Mährische Thaya (Moravská Dyje) | DIBAVOD | [`410500000100` · Weg 81870035](https://www.openstreetmap.org/way/81870035) | [`410500000100.0` · Q497411/P7227](https://www.wikidata.org/wiki/Q497411#P7227) |

Bei DIBAVOD behandelt der Abgleich einen ganzzahligen Wert mit Dezimalnullen als dieselbe Kennung. Im CSV bleiben beide Originalwerte erhalten.

## Schweizer Beispiele aus OSM

| Fluss | GEWISS | GWLNR | OSM | Wikidata-Objekt |
| --- | --- | --- | --- | --- |
| Arve | `92` | `CH0000920000` | [Relation 1224645](https://www.openstreetmap.org/relation/1224645) | [Q633819](https://www.wikidata.org/wiki/Q633819) |
| Rhône | `95` | `CH0000950000` | [Relation 1075117](https://www.openstreetmap.org/relation/1075117) | [Q602](https://www.wikidata.org/wiki/Q602) |

Die QIDs verknüpfen die Flüsse mit ihren Wikidata-Objekten. Die Schweizer Kennungen in der Tabelle sind aus OSM belegt.

## CSV-Export

```sh
flussdiagramme-waterbody-ids-export --output dist-dach --wikidata > gewaesser-ids.csv
```

Der Befehl liest die vorhandenen Gewässermodelle. Mit `--wikidata` fragt er P7227 für Modelle mit DIBAVOD-Tag und QID ab. Mit `--qid Q854608` lässt sich ein Gewässer im gewählten Bestand gezielt prüfen. Bei gezielter Prüfung erscheinen auch Werte, die ausschließlich in Wikidata vorliegen. Ohne `--wikidata` exportiert der Befehl die gespeicherten OSM-Kennungen offline.

## Weitere tschechische Kennungen

[IDVT (P12163)](https://www.wikidata.org/wiki/Property:P12163) identifiziert einen Wasserlauf. Die [hydrologische Ordnungsnummer ČHP (P4279)](https://www.wikidata.org/wiki/Property:P4279) bezieht sich auf das Einzugsgebiet. Bei Bečva stehen beispielsweise [`10100043` (IDVT)](https://www.wikidata.org/wiki/Q854608#P12163) und [`4-11-02-001` (ČHP)](https://www.wikidata.org/wiki/Q854608#P4279). IDVT erscheint in den Gewässerdaten, im Debug-Modus und im CSV für die bei Wikidata abgefragten Modelle. Mit `--wikidata --qid Q1644` lässt sich beispielsweise die Elbe gezielt prüfen, sofern sie im Bestand liegt. Die CSV kennzeichnet IDVT mit `not_comparable`, da eine belegte OSM-Zuordnung fehlt. ČHP ist hier als Referenz dokumentiert.
