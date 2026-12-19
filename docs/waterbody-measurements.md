# Gewässermesswerte

Die Gewässerdaten zeigen Wikidata-Angaben zu Einzugsgebietsgröße (P2053), Wassererneuerungszeit (P3020), Länge (P2043), vertikaler Tiefe (P4511), Umfang (P2547), Fläche (P2046) und Volumen (P2234), sofern vorhanden. Die Gewässerkennzahl P1183 steht bei OSM- und Wikidata-IDs. P3866 bleibt als bestehende LAWA-Kennung separat erhalten; beide Kennungen werden nicht gleichgesetzt.

Wikidata-Werte werden beim Öffnen des Gewässers live geladen. Länge und Umfang werden in Kilometer, Tiefe in Meter und Flächen beziehungsweise Volumen in passende metrische Einheiten umgerechnet. Zeitangaben behalten ihre ursprüngliche Einheit, insbesondere Monate und Jahre werden nicht in feste Tageszahlen umgerechnet. Unbekannte Einheiten bleiben mit ihrer Wikidata-Kennung sichtbar. Fehlende Werte erscheinen nicht als null oder als Nullmessung.

Bevorzugte Wikidata-Aussagen ersetzen normale, wenn vorhanden; zurückgewiesene
Aussagen werden nie angezeigt. Die Gewässerdaten fassen gleiche Messwerte und
vereinbare Genauigkeiten zusammen; unterschiedliche Werte stehen nach Größe
geordnet in getrennten Zeilen. Die berechnete Hauptlauflänge erscheint zusammen
mit den Längenangaben. Berechnete Hauptlauflängen und Uferumfänge werden
einheitlich nach oben auf zwei Nachkommastellen in Kilometern gerundet,
auch in Statuszeile und Faktenabgleich. Die Formatierung verwendet das deutsche
Dezimalkomma. Die Zusammenfassung und Vergleiche verwenden die ungerundeten
Berechnungswerte. Wasserflächen werden nach oben auf höchstens zwei
Dezimalstellen gerundet; fehlende oder
nicht positive Wasserflächen entfallen.
Offene Konsistenzpunkte im Faktenabgleich stehen im
[aktuellen Review](project-review-2026-10-11.md#letzte-fixes-und-verbleibende-lücken).

Bei stehenden Gewässern wird zusätzlich der Umfang aus der vollständigen OSM-Geometrie geodätisch berechnet, einschließlich Inselufern und aller Teilflächen. Der Faktenabgleich vergleicht ihn mit P2547 und benennt den Berechnungsbezug. Unterschiedlicher Wasserstand, Inseldefinitionen und Kartierungsdetails können Abweichungen verursachen. Der Vergleich ersetzt keine amtliche Messung und verändert keine Wikidata-Aussage.

Nach Installation der neuen Version und mit vorhandenem Rust-Worker genügt für vorhandene Builds:

```sh
flussdiagramme-web-assets dist-germany --waterbody-diagrams
```

Dabei wird `perimeter_m` in vorhandenen waterbody.json-Dateien aus dem jeweiligen GeoJSON ergänzt und die Website aktualisiert. Ein neuer PBF-Download oder vollständiger Build ist dafür nicht erforderlich. Neue Builds schreiben den Umfang automatisch.
