# Deklarative Ressourcen

Der Build und die Renderer sind ausschließlich in Rust implementiert. Es gibt
keine dauerhafte Python-Referenz und keinen Compare-Build.

| Quelle | Verwendung |
| --- | --- |
| `resources/diagram-paint.json` | SVG-Symbole, Musterparameter und Bezeichnungen für Rust sowie die Validierung nativer Antworten |
| `styles/radial.css` | Stylesheet des nativen Wasserflächen-Renderers |
| `resources/water-feature-rules.json` | Native Klassifikation und die OSM-Erfassungshelfer |

Rust bettet diese Dateien beim Kompilieren ein. Python liest Paketressourcen
nur für Hilfsaufgaben und Antwortvalidierung; es berechnet keine parallele
Hydrologie oder SVG-Geometrie.

`scripts/export-native-defaults.py` exportiert deklarative Standardverträge nach
`rust/catalogue-geometry/native-defaults.json`. Das ist eine Entwicklungs- und
Paketierungsaufgabe. Der installierte regionale Rust-Build startet kein Python.
Änderungen an eingebetteten Ressourcen erfordern einen Rust-Neubau.
