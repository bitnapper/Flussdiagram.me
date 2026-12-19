# Farben der Gewässerdiagramme

Fließgewässer und stehende Gewässer verwenden dieselbe Richtungspalette: Blau für den Hauptlauf beziehungsweise primären Abfluss einer Wasserfläche, Grün für Zuflüsse und Ocker für weitere Abflüsse. Bei Fließgewässern sind Quellgewässer grün und Mündungsgewässer ocker; Seitenarme bleiben Teil des blauen Hauptlaufs. Transfers verwenden ihre belegte Anschlussrolle. Ungeklärte Wasserflächen-Anschlüsse bleiben grau gestrichelt.

Die Hellmodus-Farben sind `#087ea0`, `#21875b` und `#b76814`; im Darkmode `#52cbe7`, `#83dbab` und `#ffc26d`. Chevrons sind hell im Hellmodus und dunkel im Darkmode. Beschriftungen behalten ihre normale Textfarbe. Farben ändern weder Anschlussklassifikation noch Fließrichtung.

| Bedeutung | Hellmodus | Dunkelmodus |
|---|---|---|
| Hauptlauf / primärer Abfluss        | `#087ea0` | `#52cbe7` |
| Zuflüsse / Quellgewässer            | `#21875b` | `#83dbab` |
| Weitere Abflüsse / Mündungsgewässer | `#b76814` | `#ffc26d` |

Fluss-SVGs verwenden die CSS-Variablen `--flow-main`, `--flow-inflow`, `--flow-outflow` und `--flow-chevron` in `styles/default.css`; eigene Stylesheets können diese überschreiben. Die Website verwendet dieselben Werte, ebenso die Wasserflächen-SVGs.

Das radiale Stylesheet liegt einmal in `src/flussdiagramme/styles/radial.css`;
Python liest diese Paketressource, Rust bettet dieselbe Datei ein. Die radialen
Grundfarben der Zeichenfläche und des Sees stehen in `resources/diagram-paint.json`.
Die Trennung zwischen gemeinsamen Daten und unabhängigen Renderern beschreibt
[Gemeinsame Datenquellen](shared-resources.md).

Für vorhandene Fluss-SVGs sind die neuen Linienfarben nach `flussdiagramme-web-assets DIST` bereits in der Website sichtbar. Für aktualisierte herunterladbare Fluss-SVGs muss das jeweilige SVG neu gerendert werden.
