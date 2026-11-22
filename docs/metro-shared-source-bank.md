# Mehrere Quellzuflüsse auf derselben Seite

Beim Triebwerksgraben Königsmühle Wippra (OSM Way 352108685, #741) treffen Wipper
und Hasselbach am selben Quellknoten ein. Beide liegen auf derselben Uferseite.
Zwei identische Anschlussrichtungen überlagerten Linien und Beschriftungen.

Der durchgehende Quellfluss Wipper behält seine ursprüngliche Darstellung bei
30° zur Waagerechten. Der zusätzliche Hasselbach wird darunter zwischen Wipper
und dem senkrecht abgehenden Graben platziert: 30° zur Grabenachse, entsprechend
60° zur Waagerechten. Seine Anschlusslinie reicht auf der bisherigen Uferseite
schräg nach unten; die Fließrichtung bleibt vom Zufluss zum Quellknoten gerichtet.

Die Regel gilt gespiegelt für beide Uferseiten, ohne Namen oder OSM-/Wikidata-IDs
fest einzubauen. Sie greift nur für tatsächlich sichtbare zusätzliche Zuflüsse
am Quellknoten auf der Zulaufseite eines durchgehenden Quellgewässers. Zuflüsse
an anderen Knoten, andere Uferseiten, Ausleitungen, ausgeblendete Objekte und
Fortsetzungen entlang des Hauptlaufs behalten ihre bisherige Geometrie.

Der Winkel des Quellgewässers wird nicht angepasst, auch nicht für lange Namen.
Explizite Labelwinkel bestimmen die geometrische Richtung des Anschlusses;
Ereignisart und Fließrichtung werden davon unabhängig beibehalten. Python und
Rust verwenden dieselbe Regel. Modell, Identitäten und Uferseiten bleiben erhalten.

`tests/fixtures/koenigsmuehle_wippra_source.json` enthält das am 22. November 2026
von `https://flussdiagram.me/rivers/W352108685/river.json` geladene Modell. Tests
prüfen beide Skalierungen, Spiegelung, lange Namen, Canvasgrenzen, getrennte
Textflächen, den unveränderten Quellfluss und die zum Quellknoten gerichteten
Fließrichtungspfeile.

```sh
RIVERFAHRPLAN_TEST_RUST_COMMAND=rust/catalogue-geometry/target/debug/riverfahrplan-catalogue-geometry \
  python -m pytest -q tests/test_metro_source_shared_node.py tests/test_metro_source_angles.py
```
