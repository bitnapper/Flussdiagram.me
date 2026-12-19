# Native Punktobjekte auf dem Hauptpfad

Diese Grenze klassifiziert die direkt auf dem ausgewählten Hauptpfad liegenden Punktobjekte in Rust, ordnet ihnen die vorhandenen Hauptpfaddistanzen zu und führt sie mit Quelle/Mündung zusammen. Python bleibt Standard und expliziter Fallback. `build_river_model(..., events_backend="rust", rust_command=...)` und der Referenzprüfer wählen diese Komponente ausdrücklich aus. `compare` prüft Ereigniswerte und Einfügereihenfolge exakt gegen Python und führt mit dessen Ergebnis fort. Fehler im nativen Nachweis lösen keine automatische Python-Wiederholung aus.

## Unveränderter Vertrag

`feature_specs.POINT_FEATURES` bleibt die gemeinsame deklarative Merkmalsliste für Klassifikation, Overpass-Selektoren und regionale PBF-Filter. Der Adapter überträgt ihre geordneten exakten Tagbedingungen, erforderlichen Tags und Varianten. Rust übernimmt das Matching; Python liefert keine vorklassifizierten Ergebnisse. Die erste passende Spezifikation und darin die erste passende Variante gewinnen. Taganwesenheit zählt auch bei leerem Wert oder `ford=no`, entsprechend dem bestehenden Referenzverhalten. `disused=yes` entfernt kein physisch vorhandenes Objekt. Luftschachtvarianten und andere Schachttypen bleiben unterscheidbar. Konfigurationsänderungen benötigen keine zweite Merkmalsliste im Rust-Code.

Mündung und Quelle werden zuerst angelegt, anschließend Punktobjekte in Hauptpfadreihenfolge. Ein bereits angelegtes Ereignis behält seinen ersten Typ; ein neuer nicht leerer Labeltext wird nur ergänzt, wenn er nicht bereits als Teil des vorhandenen Labels enthalten ist. Quelle und Mündung am selben Knoten ergeben weiterhin ein Mündungsereignis. Ansonsten behalten Endpunkte ihre Quell-/Mündungstypen und übernehmen den tatsächlichen OSM-Namen. Die spätere Quellflussbildung darf den Quelltyp weiterhin zu `formation` ändern. Der Name erhält keinen Eigenschaftspräfix, Objektverweis oder generischen Merkmalsnamen.

Kilometerwerte sind die vorhandenen Meterdistanzen geteilt durch 1.000. Es findet keine Wegsuche, Projektion, Neuberechnung oder Rundung statt. Die Einfügereihenfolge ist Teil des Vertrags, insbesondere bei identischen Kilometerwerten: zuerst Mündung, dann Quelle, dann innere Punktobjekte. Die abschließende bestehende Modellsortierung bleibt unverändert. Die Modelle verwenden weiterhin dieselben `RiverEvent`-Objekte mit Node-Identität und den bisherigen Standardfeldern.

## Grenze, Protokoll und Rückkehr

`--path-events` akzeptiert Schema 12 mit geordneten Hauptpfad-Nodes (`id`, `distance_m`, `tags`) und `feature_specs`. Es werden nur die Pfad-Nodes übertragen. Die Schema-1-Antwort enthält geordnete `events` mit `node_id`, `km`, `kind` und `label`. Versionen, unbekannte Felder, doppelte IDs, leere Pfade, negative/nicht endliche oder ungeordnete Distanzen und leere Merkmalstypen werden abgelehnt. Der Adapter prüft Ereignisidentitäten, Kilometerwerte, Labeltexte, Endpunkttypen und Einfügereihenfolge. Beschädigte Antworten bleiben sichtbare Fehler.

Punktobjekte abseits des Hauptpfads und ihre geometrische Projektion haben nun einen [separaten nativen Vergleichspfad](network-projection-migration.md). Way-/Relationsobjekte, Kreuzungen, Gewässerflächen, Nebenarme und Darstellung bleiben bei ihren bisherigen Komponenten. `hydrology.tagged_event` bleibt als importierter Kompatibilitätsname verfügbar; die gemeinsame Python-Implementierung liegt nun bei der Punktobjektgrenze. Der reguläre Build erhält keine neue Backend-Option oder Cacheänderung. Ein zusätzlicher Workeraufruf mit JSON dient dem Nachweis, nicht einem produktiven Leistungsversprechen. Vor der Standardumschaltung müssen die Komponenten im selben nativen Datensatz integriert und an realen Builds abgenommen werden.

## Nachweis

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --backend rust --path-backend rust --stem-backend rust --events-backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Alle Backend-Optionen haben den Standard `python`; Referenzen dürfen ausschließlich damit aufgezeichnet werden. `tests/test_path_events_rust.py` prüft acht eingefrorene vollständige Modelle in nativen und Vergleichsläufen, sechs bestehende echte PBF-Fälle und einen zusätzlichen PBF mit sämtlichen Punktmerkmalen. Weitere Fälle prüfen Unicode-Namen, große IDs, Merkmals-/Variantenpriorität, Anwesenheitsbedingungen, stillgelegte Luftschächte, einzelne Endknoten, Nullabstände, Quellflussbildung und 40 reproduzierbar variierte Tagkombinationen. Eine erweiterte Merkmalsliste funktioniert ohne Änderung des nativen Codes. Gesperrte Python-Klassifikation und Ereigniszuordnung belegen die native Ausführung; ungültige Anfragen/Antworten werden gezielt abgelehnt.

Der [Nachweisbericht](migration-proofs/path-events-reference-20261011.json) enthält Eingabehashes, Umgebung und je drei native und Vergleichsläufe ohne Unterschiede an den acht vollständigen Modellreferenzen. Die eingefrorene Referenz bleibt unverändert. Die native CI prüft Python 3.10, 3.12 und 3.14. Lokale Tests und Rust-Prüfungen sind im PR angegeben.

Die [Zuordnung und Projektion von Netzwerkknoten](network-projection-migration.md) ist nun als separate Grenze nachgewiesen. Als nächstes folgt die Kreuzungserkennung. Kreuzungen, Flächen und Nebenarme werden separat migriert; bestehende Darstellung und Reihenfolgeregeln bleiben dabei der Referenzvertrag.
