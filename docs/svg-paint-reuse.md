# Wiederverwendete SVG-Grafiken

Die vollständige SVG-Ausgabe speichert benötigte Grafikdefinitionen einmal in
`<defs>`. Sie enthält keine Liste einzelner Chevrons entlang eines Gewässers.

- Chevron-Bänder verwenden SVG-`pattern` mit einer 20-Einheiten-Wiederholung.
  Eine Zelle beschreibt die gesamte Linienbreite. Weitere Linien derselben
  Breite verwenden dieselbe Definition; Länge, Richtung und Musterphase stehen
  an der Instanz. Auch radiale Anschlussdiagramme verwenden diesen Mechanismus.
- Event-Grafiken einschließlich Wasserflächen- und Fischpass-Symbolen werden
  als `symbol` definiert und mit `use` positioniert. Hauptlauf, Seitenarme und
  Legende teilen die Definitionen. IDs, Titel, Links, Transformationen und
  Beschriftungen gehören weiterhin zur jeweiligen Ereignisinstanz.
- Definitionen werden nur bei tatsächlicher Verwendung ausgegeben. Ihre IDs
  werden deterministisch aus Geometrie und semantischen Darstellungsklassen
  gebildet. Es gibt keine externen Grafikdateien und kein erforderliches JavaScript.

Bei aufgefächerten Metro-Anschlüssen wird die Musterphase am gemeinsamen
Anschluss ausgerichtet und über waagerechten und schrägen Abschnitt fortgeführt.
Gemeinsam gezeichnete Strecken erhalten ein einziges Chevron-Band.

Python und Rust führen denselben abschließenden Ausgabeschritt aus. Die bereits
validierten internen Renderfragmente behalten ihren bestehenden Vertrag; erst
die vollständige SVG wird verdichtet. So verwenden auch gespeicherte/native
Modelle, Admin-Vorschauen, eigenständige Diagramme und eingebettete Ausgaben die
Definitionen. Neue Piktogramme mit verschachtelter Geometrie müssen diesen
Ausgabeschritt und seine Tests ausdrücklich erweitern.

Die Referenzprüfung akzeptiert nur lokale `use`-Ziele und Pattern-Referenzen des
passenden Typs. Doppelte Definitions-IDs, fehlende Ziele, externe Symbolreferenzen
und zyklische Symbolverweise werden abgelehnt. Die bisherigen Ereignis-IDs werden
nicht umnummeriert.

Prüfung:

```sh
RIVERFAHRPLAN_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry" \
  python -m pytest -q tests/test_svg_reuse.py tests/test_radial_svg_rust.py
```

Die optionale CairoSVG-Prüfung vergleicht außerdem Symbolpixel und die sichtbare
Pattern-Fläche. CairoSVG ist keine Laufzeitabhängigkeit des Generators.
