# Regressionstests für Metro-Diagramme

Für SVG-Regressionsprüfungen zählen die Anschlusspunkte, Winkel, Fließrichtungen und Labels. Feste Testmodelle halten die Topologie reproduzierbar, auch wenn sich die zugehörigen OSM-Daten später ändern. Ein Screenshot kann ergänzen, wie ein Fehler aussieht.

| Fall | Erwartung | Abdeckung |
| --- | --- | --- |
| Wiesenbeek am Hüttengraben ([#798](https://github.com/bitnapper/Flussdiagram.me/issues/798)) | Beide Teilstücke treffen sich am selben Punkt auf dem Graben, mit 30° auf beiden Seiten des Grabenpunkts. Der Zuflussname erscheint einmal. Die gespiegelte Darstellung erfüllt dieselben Bedingungen. | `test_tributary_crosses_side_stream_at_one_30_degree_junction` prüft das gerenderte SVG. |
| Kurzer Seitenarm | Aus- und Wiedereinleitung bilden eine durchgehende Linie mit runden Übergängen. | `test_short_side_stream_uses_continuous_rounded_path`. |
| Ereignisse und Zufluss an einem Seitenarm | Labels stehen außen am jeweiligen Ufer und halten Abstand. | `test_side_arm_events_and_tributaries_are_labeled_outward_with_spacing`. |
| Gemeldeter Seitenarm ([#373](https://github.com/bitnapper/Flussdiagram.me/issues/373)) | Die Ein- und Ausleitung aus dem bestätigten Gewässermodell treffen im SVG jeweils den richtigen Hauptlaufpunkt. | Offen. Zuerst den betroffenen Ausschnitt und die Soll-Anschlüsse festhalten. |
| Oberer und Unterer Pandelbach ([#638](https://github.com/bitnapper/Flussdiagram.me/issues/638)) | Die Verzweigung bleibt erkennbar. Beide Läufe erreichen die Markau an ihren jeweiligen Mündungspunkten. | Offen. Zuerst die beiden Mündungen in einer festen Testdatei abbilden. |

Gezielte Prüfung mit dem aktuellen Rust-Worker:

```sh
cargo build --manifest-path rust/catalogue-geometry/Cargo.toml
FLUSSDIAGRAMME_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/debug/flussdiagramme-catalogue-geometry" \
  python -m pytest -q tests/test_svg_renderer.py \
  -k 'tributary_crosses_side_stream or short_side_stream or side_arm_events'
```
