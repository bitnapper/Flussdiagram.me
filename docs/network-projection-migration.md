# Native Projektion von Netzwerkknoten

Diese Grenze übernimmt die Zuordnung und Projektion von Punktobjekten abseits des ausgewählten Hauptpfads. Python bleibt Standard und expliziter Fallback. `build_river_model(..., projection_backend="rust", rust_command=...)` und der Referenzprüfer wählen Rust ausdrücklich aus. `compare` prüft Ereignisse, deren Reihenfolge sowie das gewählte Segment, den Projektionsanteil und den quadrierten Abstand exakt gegen Python und führt mit dessen Ergebnis fort. Eine beschädigte native Antwort wird nicht automatisch durch Python ersetzt.

## Unveränderter Vertrag

Eine Relation qualifiziert sich, wenn eines ihrer Way-Mitglieder zu den Haupt-Ways gehört. Ihr Typ wird weiterhin nicht zusätzlich eingeschränkt. Kandidaten sind die Nodes ihrer verfügbaren Way-Mitglieder und ihre direkten Node-Mitglieder. Relationsreihenfolge bleibt erhalten; innerhalb jeder Relation werden Kandidaten nach Integer-ID betrachtet. Bereits zugeordnete Nodes und fehlende Nodes werden übersprungen. Derselbe Node wird nur einmal ausgegeben, mit der Herkunft der ersten qualifizierenden Relation. Ein Way-Bezug hat innerhalb dieser Relation Vorrang vor direkter Node-Mitgliedschaft.

Die bestehende gemeinsame Merkmalsliste liefert sowohl allgemeine Semantik als auch das Gate für `network_node`-Merkmale. Rust wertet beide Regelmengen selbst aus. Allgemeine Semantik bleibt die erste passende Regel der vollständigen Liste; das Scope-Gate ist eine separate Prüfung. Deshalb bleibt auch bei überlagerten Tags die bisherige Priorität erhalten. Stillgelegte Luftschächte und andere Schachttypen bleiben sichtbar. Neue Netzwerkmerkmale benötigen keine zweite hart codierte Liste im Rust-Code.

Für jedes gültige Hauptpfadsegment wird dieselbe lokale Koordinatenprojektion berechnet: mittlere Breite, Cosinus-Skalierung, Skalarprodukt und auf das Segment begrenzter Projektionsanteil. Zusammenfallende Koordinaten ergeben Anteil 0. Die Auswahl vergleicht wie Python das Tupel aus quadriertem Abstand, erster Node-ID, zweiter Node-ID und Anteil. Es gewinnt daher nicht pauschal das zuerst betrachtete Segment. Kilometer entstehen aus bestehender Startdistanz plus Anteil mal vorhandener Kantenlänge, geteilt durch 1.000; weder Hauptpfad noch Distanzen werden neu bestimmt.

Auch die Rechenfolge bleibt erhalten. Python verwendet für die Abstandsquadrate Float-Potenzierung mit Laufzeitexponent 2; einfache Multiplikation kann anders runden. Rust erhält diesen Laufzeit-Potenzaufruf und verhindert seine Optimierung zu Multiplikation. Es wird keine numerische Toleranz zur Entscheidung über Segmente verwendet. Geodätische Kantenlängen bleiben Werte der bestehenden Graphkomponente; neue Genauigkeits-, Distanzschwellen- oder Plausibilitätsregeln werden nicht eingeführt.

Die erzeugten `RiverEvent`-Objekte behalten Node-Identität, tatsächlichen OSM-Namen und `network_node_projection` beziehungsweise `relation_node_projection`. Die zusätzlichen Auditwerte dienen ausschließlich dem Komponentenvergleich und gelangen nicht in River-JSON, GeoJSON oder SVG. Die bestehende Darstellung und spätere Ereignissortierung bleiben unverändert.

## Übergabe und verbleibende Grenzen

`--network-projection` akzeptiert Schema 13 mit vorhandenen Nodes/Koordinaten/Tags, Way-Node-Folgen, geordneten kompakten Relationsmitgliedschaften, Haupt-Ways, bereits zugeordneten Nodes, Hauptpfadsegmenten und beiden Merkmalslisten. Der Adapter stellt nur Nodes/Ways bereit, die für Hauptpfad und referenzierte Kandidaten benötigt werden; die kompakte Relationsmitgliedschaft bleibt in Datensatzreihenfolge. Es wird kein vollständiger regionaler Datensatz mit sämtlichen Tags übertragen. Rust prüft die Zuordnung, klassifiziert und projiziert die Kandidaten.

Die Schema-1-Antwort enthält geordnete Ereignisse samt internem Projektionsnachweis. Versionen, unbekannte Felder, doppelte Objekt-IDs, Segmentreferenzen, Koordinaten und Längen werden geprüft. Fehlende referenzierte Ways/Nodes bleiben wie bisher überspringbar; ungültige vorhandene Objekte und nicht endliche Rechenergebnisse bleiben Fehler. Der Adapter prüft auch Herkunft, Reihenfolge, bereits zugeordnete IDs, Labeltexte, Projektionsanteil und die Kilometerableitung.

`hydrology._project_network_node_features` bleibt als importierter Kompatibilitätsname verfügbar. Die Python-Referenz liegt nun in `network_projection.py`; die bestehende Implementierung ist dort unverändert, ergänzt um optionale Auditwerte für den Nachweis. Die nativen Komponenten nutzen denselben Regelmatcher wie die direkte Punktobjektzuordnung. Der reguläre Build erhält keine neue Backend-Option oder Cacheänderung. JSON-Transport und ein zusätzlicher Worker bleiben im Vergleichspfad; dies ist kein produktiver Leistungsnachweis oder durchgehend nativer Build. Kreuzungen, Way-/Relationsereignisse, Flächen, Nebenarme und inverse Kanalklassifikation bleiben bei ihren bisherigen Grenzen.

## Nachweis

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --backend rust --path-backend rust --stem-backend rust \
  --events-backend rust --projection-backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Alle Backend-Optionen haben den Standard `python`; Referenzen dürfen nur damit aufgezeichnet werden. `tests/test_network_projection_rust.py` prüft acht eingefrorene vollständige Modelle, sechs bestehende echte PBF-Fälle und zwei zusätzliche PBFs mit Luftschächten über direkte beziehungsweise Way-Mitgliedschaft. Weitere Fälle prüfen fehlende Objekte, Mehrfachmitgliedschaft, bereits zugeordnete Nodes, Relationsreihenfolge, allgemeine Merkmalspriorität, Scope-Erweiterung, begrenzte Projektionsanteile, zusammenfallende Geometrie, Nulllängen, Node-ID-Gleichstände, benachbarte Float-Koordinaten und 70 reproduzierbar variierte Geometrien einschließlich großer IDs. Gesperrte Python-Funktionen belegen native Klassifikation und Projektion. Ungültige Anfragen und beschädigte Antworten werden gezielt abgelehnt.

Lokale Abnahme am 11.10.2026: 1.249 Python-Tests erfolgreich, darunter 67 neue Tests dieser Grenze; neun Rust-Tests, Formatprüfung und Clippy mit Warnungen als Fehler erfolgreich. Die acht vollständigen Modellreferenzen bleiben in jeweils drei nativen und Vergleichsläufen unverändert. Eingabehashes, Testquellenhash, Umgebung und Laufdaten stehen im [Nachweisbericht](migration-proofs/network-projection-reference-20261011.json). Die native CI prüft Python 3.10, 3.12 und 3.14.

Die darauf folgende [Kreuzungserkennung](crossings-migration.md) ist als separate native Grenze nachgewiesen. Die produktive Integration und eine Standardumschaltung benötigen weiterhin einen durchgehend geprüften Übergabepfad und reale Build-Abnahme.
