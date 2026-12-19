# Mehrere Quellzuflüsse auf derselben Seite

Beim Triebwerksgraben Königsmühle Wippra (OSM Way 352108685, #741) treffen Wipper
und Hasselbach am selben Quellknoten ein. Beide liegen auf derselben Uferseite.
Zwei identische Anschlussrichtungen überlagerten Linien und Beschriftungen.

Der durchgehende Quellfluss Wipper behält seine ursprüngliche Darstellung bei
30° zur Waagerechten. Der zusätzliche Hasselbach wird darunter zwischen Wipper
und dem senkrecht abgehenden Graben platziert: 90° zur Grabenachse, also
waagerecht. Seine Anschlusslinie bleibt auf der bisherigen Uferseite; die
Fließrichtung bleibt vom Zufluss zum Quellknoten gerichtet.

Die Regel gilt gespiegelt für beide Uferseiten, ohne Namen oder OSM-/Wikidata-IDs
fest einzubauen. Sie greift nur für tatsächlich sichtbare zusätzliche Zuflüsse
am Quellknoten auf der Zulaufseite eines durchgehenden Quellgewässers. Zuflüsse
an anderen Knoten, andere Uferseiten, Ausleitungen, ausgeblendete Objekte und
Fortsetzungen entlang des Hauptlaufs behalten ihre bisherige Geometrie.

Der Winkel des Quellgewässers wird nicht angepasst, auch nicht für lange Namen.
Der waagerechte Zufluss erhält seine Beschriftung unterhalb der Linie,
auch bei mehrzeiligen Namen. Die geometrische Richtung des Anschlusses,
Ereignisart und Fließrichtung werden unabhängig voneinander beibehalten.
Python und Rust verwenden dieselbe Regel. Modell, Identitäten und Uferseiten bleiben erhalten.

`tests/fixtures/koenigsmuehle_wippra_source.json` enthält das am 22. November 2026
von `https://flussdiagram.me/rivers/W352108685/river.json` geladene Modell. Tests
prüfen beide Skalierungen, Spiegelung, lange Namen, Canvasgrenzen, getrennte
Textflächen, den unveränderten Quellfluss und die zum Quellknoten gerichteten
Fließrichtungspfeile.

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND=rust/catalogue-geometry/target/debug/flussdiagramme-catalogue-geometry \
  python -m pytest -q tests/test_metro_source_shared_node.py tests/test_metro_source_angles.py
```
