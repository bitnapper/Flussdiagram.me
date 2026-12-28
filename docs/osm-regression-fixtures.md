# OSM-Regressionstests für Flussmodelle und Diagramme

Reale Fälle liegen als kleine OSM-API-JSON-Auszüge unter `tests/fixtures/`.
Der zugehörige Test lädt den eingefrorenen Auszug über `OsmDataset`, baut
das native Flussmodell und prüft die fachlich entscheidenden Felder. Bei
Darstellungsfehlern prüft er zusätzlich das SVG anhand der Objektkennungen.
Die Tests laufen mit einem lokalen Rust-Worker ohne Zugriff auf die OSM-API.
Eine spätere Änderung in OSM wirkt sich erst nach einer bewussten
Aktualisierung der Testdatei aus.

Wenn ein neuer Fall hinzukommt, speichere die relevanten Objekte mit
Koordinaten, Tags, Wegreihenfolge und Relationsrollen. Entferne unbeteiligte
Objekte und kürze lange Wege außerhalb des Bereichs, der für den Fehler
entscheidend ist. Halte Quelle, Datum und Kürzungen fest. Das erwartete
Verhalten steht im Test.

## Kleine Holtemme

`tests/fixtures/kleine_holtemme_mouth.json` enthält einen reduzierten Auszug
der OSM-API vom 14. Dezember 2026. Gespeichert sind die Wasserlaufrelationen
20043455 und 2167518 mit den gekürzten Wegen 1054252153 und 846672214, der
gemeinsame Mündungsknoten 11300255868 samt Rolle `mouth` und das vollständig
erhaltene Beckenpolygon 1561757810. Das Becken überdeckt den Mündungspunkt
ohne gemeinsamen Uferknoten. `destination=Holtemme` bestätigt den direkten
Anschluss. Quelle: OpenStreetMap, © OpenStreetMap-Mitwirkende, ODbL.

Der Test erwartet die Holtemme (Q471338) als Mündungsgewässer im Modell und
im SVG. Der Publikationstest erwartet zugleich einen Flowline-Hinweis für den
letzten Abschnitt innerhalb des Beckens, solange der betroffene Way als
`waterway=stream` erfasst ist. Mit `waterway=flowline` oder einem beliebigen
`tunnel=*` am betroffenen Hauptlauf-Way entfällt der Hinweis für diesen
Abschnitt. Offene Nachbarabschnitte und die Prüfung des Verlaufs innerhalb
der Wasserfläche bleiben davon unabhängig.
Gegenproben prüfen den Vorrang eines benannten Wasserpolygons und
das Verhalten bei fehlender Mündungsrolle oder fehlendem `destination`.

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry" \
  python -m pytest -q tests/test_kleine_holtemme_mouth.py
```
