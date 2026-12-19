# Native Ereignisse aus Ways und Bauwerksrelationen

`project_way_events` verarbeitet Ways und Bauwerksrelationen mit einem wählbaren Backend. Der gemeinsame Projektor `structure_events.project_events` unterstützt für Vergleichstests auch die ausschließliche Verarbeitung von Relationen. `backend="python"` bleibt Standard und expliziter Fallback. `rust` verwendet den Worker, `compare` verlangt exakt gleiche Ereignisse einschließlich Kilometerwerten, Reihenfolge, Trefferintervallen und Herkunft. Ein Workerfehler führt zu einem Fehler; es gibt keinen verdeckten Backendwechsel. Im Referenzprüfer heißt die unabhängige Auswahl `--structure-backend`. Der normale Regional-Build bleibt unverändert.

## Vertrag

`--structure-events` erhält Schema 15 mit Nodes, geordneten Ways und Relationen, eindeutigem Hauptpfad samt Distanzen, Hauptpfadsegmenten samt WGS84-Längen, bereits zugeordneten Node-Ereignissen und vorhandenen Durchflussabschnitten. Relationsmitglieder werden als geordnete Way- und Node-Referenzen übergeben. Rollen begrenzen die Bauwerksmitgliedschaft bisher nicht; doppelte Mitglieder, fehlende Referenzen und fehlende geometrische Nodes bleiben entsprechend behandelt. Die Klassifikation verwendet dieselben geordneten Regeln wie Python; `waterway=security_lock` wird nur bei Bauwerksrelationen als Wehr berücksichtigt.

Rust übernimmt:

- Reduktion eines Staumauer-/Wehr-Ways auf den Mittelpunkt seines Hauptpfad-Trefferintervalls; Treffer sind eindeutig und nach Hauptpfad geordnet.
- Unterdrückung eines Ways oder einer Relation bei einem bereits gleichartig zugeordneten Hauptpfad-Node.
- Zuordnung einer Staumauer ohne Hauptpfadkontakt über gemeinsame Wasserflächen-Randknoten. Das nahe Ende des Durchflussabschnitts entscheidet; bei gleichem Abstand gilt das untere Ende. Die Kandidatenwahl verwendet Abstand, Abschnittslänge, Objekttyp und ID; bei vollständig gleichem Schlüssel bleibt der erste Abschnitt erhalten.
- Zusammenführung direkter Node-Mitglieder und Way-Mitglieder einer Bauwerksrelation. Geometrische Schnittpunkte ergänzen das Intervall; auch bei mehreren Treffern entsteht genau ein Relationsereignis.
- Ersatz der Way-Ereignisse durch ein tatsächlich dargestelltes Relationsereignis. Die übrigen Ways bleiben in Einfügereihenfolge, anschließend folgen die Relationen in Einfügereihenfolge.

Die Schnittpunktrechnung ist mit der nativen Brückenerkennung geteilt. Die quadratischen Randabstände verwenden den bereits nachgewiesenen Laufzeit-Potenzaufruf, damit die bisherige Python-Rundung von `float ** 2` auch bei knappen Gleichständen erhalten bleibt. Der Vergleich toleriert keine Abweichung der ausgegebenen Ereignisse.

Ungültige Schemata, unbekannte Felder, doppelte Objekt-IDs, doppelte Hauptpfadpositionen, ungültige Regeln und nicht endliche Eingabewerte werden abgelehnt. Die Antwort verwendet Schema 1. Der Adapter prüft Objektidentität, Klassifikation, Labels, Ordnung, Trefferknoten, Intervalle, Mittelpunkte, Wasserflächenherkunft und doppelte Mitgliedsereignisse. Wiederholte Wasserflächen-IDs werden bei der Prüfung nicht zu einem einzigen Abschnitt zusammengezogen.

## Grenzen dieses Schritts

Die Knoten-/Punktlageerkennung der Wasserflächen-/Durchflussabschnitte (`find_passages`) besitzt inzwischen einen [eigenständigen nativen Nachweis](passage-nodes-migration.md). Die [native Polygonstufe](passage-polygons-migration.md) ist inzwischen separat auswählbar; Python/Shapely bleibt dabei Standard und Fallback. Die abschließende Ausrichtung aller Staumauerereignisse auf die untere Durchflussgrenze (`snap_dams_to_passage_boundaries`) besitzt inzwischen einen [eigenständigen nativen Nachweis](dam-boundaries-migration.md). Diese Bauwerksprojektion schaltet die abschließende Ausrichtung nicht automatisch um. Die bisherigen WGS84-Längen (`GEOD.inv`) werden wie bei der Kreuzungserkennung im Übergangsadapter berechnet. Die neue native Grenze umfasst Zuordnung und Projektion von Infrastrukturereignissen, keine Änderung des Darstellungsdesigns.

Der JSON-Adapter dient dem getrennten Nachweis. Für die produktive Integration sollen die nativen Komponenten einen gemeinsamen Datensatz verwenden; wiederholte Vollübertragungen sind kein geplantes Build-Verfahren. Laufdaten dieses Nachweises enthalten den Workertransport und belegen keine Beschleunigung eines Regional-Builds. Python wird erst nach gesonderter Integrations- und realer Build-Abnahme abgelöst.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Alle Backend-Optionen bleiben auf `python` voreingestellt; Referenzen dürfen nur damit aufgezeichnet werden. `tests/test_structure_events_rust.py` prüft 102 Fälle einschließlich Tag-Prioritäten, Node-Unterdrückung, Relationsersatz, direkter Node-Mitglieder, aller Mitgliedsrollen, fehlender Referenzen, kombinierter geometrischer und topologischer Treffer, großer IDs, Rand-Gleichstände, 100 reproduzierbarer Wasserflächenzuordnungen, erweiterter gemeinsamer Regeln und beschädigter Anfragen/Antworten. Gesperrte Python-Projektionsfunktionen belegen die native Ausführung. Die bestehenden Kreuzungstests prüfen zusätzlich die gemeinsam verwendete Schnittpunktrechnung.

Lokale Abnahme am 11.10.2026: 1.411 Python-Tests, zehn Rust-Tests, Formatprüfung und Clippy mit Warnungen als Fehler erfolgreich.

Acht eingefrorene vollständige Modelle bleiben in jeweils drei Rust- und Vergleichsläufen unverändert. Ein echter synthetischer PBF mit Regionalfilter prüft Graphparität und vollständige Hydrologie einschließlich Staumauer am Wasserflächenrand und Bauwerksrelation. Eingabehashes, Testquellenhash, Umgebung und Laufdaten stehen im [Nachweisbericht](migration-proofs/structure-events-reference-20261011.json). Die native CI prüft Python 3.10, 3.12 und 3.14.

Die abschließende Staumauerzuordnung sowie die Knoten-/Punktlageerkennung und [Polygonstufe](passage-polygons-migration.md) der Durchflussabschnitte sind inzwischen separat nachgewiesen. Auch die [Quell-/Mündungsflächenwahl](terminal-waterbodies-migration.md) besitzt inzwischen einen eigenen Nachweis. Auch [Quellzusammenflüsse und Quellbeschreibung](source-classification-migration.md) sind nun separat nachgewiesen. Auch die [gerichteten Endpunktanschlüsse](endpoint-connections-migration.md) sind separat nachgewiesen; die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ebenso. Terminalkontext-Zuordnungen folgen als nächste Grenze.
