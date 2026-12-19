# Beschriftungen an Gewässerflächen

Die abschließende Metro-Kollisionsprüfung berücksichtigt benannte Wasserflächen
als Hindernisse. Das schützt insbesondere mehrzeilige Eventlabels, deren Event
außerhalb einer Fläche liegt, deren Text aber in die Fläche hineinragen würde.

Schräge Anschlusslinien reservieren nur den Teil ihres Strichs auf Höhe des
jeweiligen Textblocks. Das große umschließende Rechteck einer Diagonale zählt
nicht mehr vollständig als Hindernis. Bei aufgefächerten Anschlüssen werden der
waagerechte gemeinsame Abschnitt und die anschließende Diagonale berücksichtigt.
Diese interne Kollisionsgeometrie erzeugt keine zusätzlichen SVG-Elemente.

Auch Gewässernamen prüfen die Gegenseite erneut, nachdem frühere Beschriftungen
ihren endgültigen Platz erhalten haben. So führt ein verschobenes Eventlabel
nicht zu einem langen horizontalen Umweg des Gewässernamens, wenn gegenüber
noch Platz ist. Name, OSM-Identität und Gewässertopologie bleiben unverändert.

Die Regression mit einem Zufluss, einem Wehr und einem durchflossenen See zeigt
den Namen unmittelbar am freien Ufer: Abstand zur Flussachse 49 statt 240
SVG-Einheiten, bei unveränderter Höhe. Eine zweite Regression prüft den Abstand
eines mehrzeiligen Eventlabels zur Wasserfläche. Beide gelten für alle sechs
benannten Flächenarten und für Python und Rust.

Die am 22. November 2026 veröffentlichten Modelle von Oder (einschließlich
Oderteich), Radau und Schlungwasser wurden zusätzlich in beiden vertikalen
Skalierungen geprüft. Ihre Beschriftungspositionen bleiben gegenüber dem
vorherigen Code unverändert; die älteren Screenshots aus #571 lassen sich mit
diesen aktuellen Daten nicht reproduzieren. Python- und Rust-SVG stimmen auch
für diese Modelle überein. Das Issue ist deshalb damit nicht insgesamt erledigt.

Gezielter Testlauf:

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND=rust/catalogue-geometry/target/debug/flussdiagramme-catalogue-geometry \
  python -m pytest -q tests/test_metro_water_label_clearance.py tests/test_metro_render_plan_rust.py
```
