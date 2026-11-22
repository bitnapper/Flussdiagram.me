# Mehrere Quellzuflüsse auf derselben Seite

Beim Triebwerksgraben Königsmühle Wippra (OSM Way 352108685, #741) treffen Wipper
und Hasselbach am selben Quellknoten ein. Der Hasselbach ist links eingeordnet;
auch der obere Abschnitt des durchgehenden Quellflusses Wipper liegt links.
Zwei identische 30°-Richtungen überlagerten deshalb Linien und Beschriftungen.

Die Metro-Darstellung verwendet für den durchgehenden Quellfluss mindestens 60°, wenn am
selben Quellknoten auf dessen Zulaufseite ein weiterer sichtbarer
Zufluss eintritt. Dieser Zufluss bleibt bei 30° und liegt dadurch unter dem
Hauptquellfluss. Die Regel ist gespiegelt für beide Fließrichtungen identisch;
sie verwendet keine Gewässernamen, QIDs oder fest eingebauten OSM-Kennungen.
Bei mehrzeiligen Zuflusslabels wächst der Winkel anhand ihrer Textblockhöhe
und der vorhandenen Anschlussbreite weiter, damit auch lange Namen getrennt bleiben.

Ohne diesen Konflikt bleiben Quellflüsse bei 30°. Fortsetzungen entlang des
Hauptlaufs, ausgeblendete Fischpässe, Ausleitungen und Zuflüsse an anderen
Knoten lösen die Regel nicht aus. Kompakte und breite Layouts bleiben unverändert.
OSM-Identitäten, Uferseiten und die hydrologische Modellierung werden nicht
verändert. Die größere Höhe wird in Canvas, Textposition, Interaktionsfläche,
Linie und Fließrichtungsmuster berücksichtigt; Python und Rust verwenden
dieselbe Regel.

`tests/fixtures/koenigsmuehle_wippra_source.json` enthält das am 22. November 2026
von `https://flussdiagram.me/rivers/W352108685/river.json` geladene Modell als
reproduzierbare Regression. Die Tests prüfen zusätzlich Spiegelung, beide
Skalierungen, eigenständige/eingebettete SVGs, lange Namen und die tatsächlichen
gedrehten Textflächen statt nur ihrer umschließenden Rechtecke.

```sh
RIVERFAHRPLAN_TEST_RUST_COMMAND=rust/catalogue-geometry/target/debug/riverfahrplan-catalogue-geometry \
  python -m pytest -q tests/test_metro_source_shared_node.py tests/test_metro_source_angles.py
```
