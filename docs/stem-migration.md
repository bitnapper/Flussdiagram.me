# Native Terminalprüfung und Hauptpfaddistanzen

Diese Grenze übernimmt den Terminalkontext des ausgewählten Gewässers und seine kumulierten Hauptpfaddistanzen in Rust. Python bleibt Standard und expliziter Fallback. Der reguläre Build erhält keine neue Backend-Option und keine Cacheänderung. `build_river_model(..., stem_backend="rust", rust_command=...)` und der Referenzprüfer wählen diese Grenze ausdrücklich aus; `compare` prüft exakt gegen Python und führt mit dessen Ergebnis fort. Fehler im nativen Nachweis bleiben sichtbar, ohne automatische Python-Wiederholung.

## Fachlicher Vertrag

Eine eigenständige Gewässeridentität und genau zwei Endknoten des Hauptgraphen sind Voraussetzung. Ein gemeinsamer Elternfluss muss als River-/Stream-Relation an beiden Enden anschließen. Seine Hauptmitglieder dürfen die Ziel-Ways nicht beanspruchen und müssen eine eindeutige gerichtete Verbindung zwischen den Enden belegen. Kontakte innerhalb des Zielhauptlaufs, fehlende Fortsetzungen vor und hinter der Elternroute, Gegenrichtungen und mehrere Elternflüsse bleiben dieselben geordneten Diagnosen wie in Python. Auch alternative Mitglieder des Elternflusses dürfen keine weiteren Kontakte oder Identitätsüberschneidungen erzeugen. Gewässertyp allein, Name, Länge oder ungerichtete Erreichbarkeit beweisen keine Elternschaft.

Die ungewichtete Elternroute verwendet bidirektionale BFS mit der bisherigen Nachbarreihenfolge und Auswahl der kleineren Suchfront. Bei gleich großen Fronten beginnt die Vorwärtssuche. Der Python-Adapter stellt die bisherige Set-Iteration der Relations-Hauptmitglieder bereit; Rust baut und durchsucht den gerichteten Graphen. IDs bleiben Integer, auch oberhalb der exakten Float-Darstellung.

Sobald gemeinsame Elternkandidaten existieren, verhindert ein stehendes Gewässer an einem der Enden weiterhin die Elterninterpretation und deren Diagnosen. Diese Geometrieprüfung bleibt bei `find_mouth_waterbody` in Python. Fluss-/Kanalflächen gelten weiterhin nicht als stehende Gewässer. Rust liefert dafür zusätzlich das Kandidatenkennzeichen; erst nach dem Geometrieveto wird der Terminalkontext zur Orientierung verwendet.

Der bewiesene Mündungsknoten kann die gewählte Pfadfolge umkehren. Erst danach werden die zugehörigen Kantenlängen in dieser Reihenfolge kumuliert, mit 0 Metern an der Mündung. Es findet keine weitere Wegsuche statt: Seitenarme und kürzere Nachbarschaftsverbindungen beeinflussen weder Länge noch Ereignispositionen. Die Addition bleibt sequenziell und unkompensiert wie die bisherige Distanzschleife, auch auf Python 3.12 und neuer. Orientierung, Pfadfolge und kumulierte Distanzen werden ohne Toleranz verglichen.

## Protokoll und verbleibende Grenzen

`--terminal-context` akzeptiert Schema 10: Hauptgraph und Pfad, Haupt-Ways, Ways an den Enden, verfügbare Nodes, benötigte Ways/Relationen und Relationsmitgliedschaften. Es werden nur die hierfür benötigten Objekte übertragen, kein vollständiger regionaler Datensatz. Die Schema-1-Antwort enthält `has_candidates`, `context` und `diagnostics`. Way-Mengen werden für den Transport sortiert und im Adapter wieder als Mengen hergestellt; die Elternroute und Diagnosen behalten ihre fachliche Reihenfolge.

`--stem-positions` akzeptiert Schema 11 mit Pfad, dazugehörigen Kantenlängen und optionalem bewiesenem Mündungsknoten. Die Schema-1-Antwort enthält `path_node_ids` und dazu parallele `distances_m`. Beide Modi prüfen Versionen, Felder, Identitäten, Gewichte und Pfadkonsistenz. Negative/nicht endliche Längen und überlaufende Distanzsummen werden abgelehnt. Der Adapter prüft auch Elternrouten gegen die gerichteten Relationsmitglieder und lässt beschädigte Antworten nicht durchfallen.

Die beiden Workeraufrufe und ihre JSON-Übergaben sind Vergleichsgrenzen, kein produktiver Leistungsnachweis. Die Geometrieprüfung, projizierte Ereignisse, Nebenarme und die inverse Kanalklassifikation bleiben Python. Direkt auf dem Hauptpfad liegende Punktobjekte haben nun einen [separaten nativen Vergleichspfad](path-events-migration.md). Letztere verwendet den weiterhin unveränderten Python-Standard der Terminalprüfung. Der Ordnungsadapter der vorangehenden Hauptauswahl bleibt ebenfalls bestehen. Eine durchgehend native Verarbeitung im selben Datensatz und eine reale Build-Abnahme sind Voraussetzung für eine spätere Standardumschaltung.

## Nachweis

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --backend rust --path-backend rust --stem-backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Alle drei Backend-Optionen haben den Standard `python`. Referenzen dürfen nur damit aufgezeichnet werden. `tests/test_stem_rust.py` prüft acht eingefrorene vollständige Modelle in nativen und Vergleichsläufen sowie sechs echte PBF-zu-Modell-Fälle. Dazu kommen alter Rhumekanal, Mühlengraben/Juessee, widersprüchliche Richtungen, zusätzliche Kontakte, alternative Routen, fehlende Nodes, mehrdeutige Eltern, Geometrieveto, sämtliche Fließgewässertypen, große IDs und 50 reproduzierbar variierte Elternrouten mit Gleichständen. Gesperrte Python-Referenzfunktionen belegen die native Ausführung; ungültige Anfragen und Antworten werden gezielt abgelehnt.

Lokale Abnahme am 11.10.2026: 1.113 Python-Tests erfolgreich, darunter 86 neue Tests dieser Grenze; sechs Rust-Tests, Formatprüfung und Clippy mit Warnungen als Fehler erfolgreich. Acht vollständige Modelle in jeweils drei nativen und Vergleichsläufen ohne Unterschiede. Eingabehashes, Umgebung und Vergleichslaufdaten stehen im [Nachweisbericht](migration-proofs/stem-reference-20261011.json). Die native CI prüft Python 3.10, 3.12 und 3.14. Die bestehende eingefrorene Referenz wurde nicht verändert.

Die [direkte Ereigniszuordnung zum Hauptpfad](path-events-migration.md) ist als nächste Grenze nachgewiesen; anschließend folgt die Projektion von Netzwerkknoten. Geometrie, Nebenarme und produktive Integration bleiben separat abzunehmen; bestehende Darstellungsregeln werden dabei nicht geändert.
