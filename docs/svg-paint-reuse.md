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

Python und Rust erzeugen bereits die internen Renderfragmente direkt mit
Muster- und Symbolreferenzen. Ein Chevron-Band besteht unabhängig von der
Streckenlänge aus einem Rechteck mit Musterfüllung und seinem Clip; es gibt
keine Schleife mehr, die einzelne Pfeilpolygone entlang der Strecke erzeugt.
Ereignisinstanzen enthalten ihre Position, Identität und ihren Titel sowie
einen `use`-Verweis. Die Symbolgeometrien entstehen einmal im gemeinsamen
Definitionskatalog, nicht bei jedem Ereignis erneut. Pfade, Kreisradien,
Musterparameter und Bezeichnungen stammen für beide Sprachen aus derselben
Paketressource `resources/diagram-paint.json`; Rust bettet sie beim Kompilieren
ein. Details: [Gemeinsame Datenquellen](shared-resources.md).

Beim Zusammensetzen des Dokuments werden nur die tatsächlich referenzierten
Definitionen in `defs` eingefügt. Der Zeicheninhalt der Fragmente wird dabei
nicht umgeschrieben. Die frühere nachträgliche Ersetzung vollständiger
Einzelgrafiken (`compact_svg`/`svg_reuse::compact`) ist entfernt. Auch
gespeicherte/native Modelle, Admin-Vorschauen, radiale Anschlussdiagramme,
eigenständige und eingebettete Ausgaben verwenden diesen direkten Pfad.
Neue Piktogramme gehören in den Definitionskatalog und benötigen dieselben
Referenz- und Darstellungsprüfungen wie bestehende Symbole.

Die nativen Fragmentprüfungen akzeptieren ausschließlich bekannte lokale
Symbolreferenzen und prüfen Musterbreite, Phase, Ausschnitt und numerische
Parameter vor dem Zusammenbau. Öffentliche Ereignis-IDs, Titel, Links und
Positionen bleiben unverändert. Die privaten Muster-IDs enthalten die
Linienbreite, beispielsweise `rfp-chevron-5p00` für 5,00 SVG-Einheiten.

Die Referenzprüfung akzeptiert nur lokale `use`-Ziele und Pattern-Referenzen des
passenden Typs. Doppelte Definitions-IDs, fehlende Ziele, externe Symbolreferenzen
und zyklische Symbolverweise werden abgelehnt. Die bisherigen Ereignis-IDs werden
nicht umnummeriert.

Prüfung:

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry" \
  python -m pytest -q tests/test_svg_reuse.py tests/test_radial_svg_rust.py
```

Die optionale CairoSVG-Prüfung vergleicht außerdem Symbolpixel und die sichtbare
Pattern-Fläche mit der vor dieser Umstellung gespeicherten Referenz
`tests/fixtures/svg-paint-before-direct.svg`. Weitere Tests prüfen, dass bereits
die Fragmente keine Einzelpolygone oder wiederholten Symbolpfade enthalten,
auch für eine Strecke mit einer Billion SVG-Einheiten. CairoSVG ist keine
Laufzeitabhängigkeit des Generators.
