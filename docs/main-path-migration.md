# Native Hauptkomponente und Hauptpfadauswahl

Die nächste Komponentengrenze übernimmt `main_component`, `choose_mouth` und `main_path` in Rust. Python bleibt der Standard und explizite Fallback. Ereignisse, Anschlüsse, Nebenarme, Terminalkontext und kumulierte Distanzen gehören weiterhin zur Python-Hydrologie. Insbesondere darf deren bestehende Richtungsberichtigung bei rückkehrenden Kanälen den gewählten Pfad anschließend weiterhin umkehren.

## Fachlicher Vertrag

Nur `main_edge_keys` bilden den Auswahlgraphen; kürzere Seitenarme werden nicht zur Hauptpfadauswahl herangezogen. Die Hauptkomponente ist die Komponente mit der größten gesamten Kantenlänge. Bei gleichen Werten gewinnt die zuerst gefundene Komponente. Mündungskandidaten sind Endknoten, bei Kreisläufen sämtliche Knoten. Die Bewertung entspricht Python: eingehende minus ausgehende Stimmen, dann eingehende Stimmen, dann negative ausgehende Stimmen. Stimmen für Verbindungen außerhalb der Hauptkomponente oder nicht vorhandene Hauptkanten zählen nicht.

Die Quelle ist der zuerst erreichte Knoten mit der größten kürzesten Entfernung zur ausgewählten Mündung. Dijkstra verwendet einen laufenden Zähler zur Auflösung gleicher Heap-Distanzen; OSM-IDs werden dafür nicht sortiert. Der anschließende konkrete kürzeste Pfad wird wie bei NetworkX bidirektional gesucht. Beide Schritte sind notwendig: Nur Vorgänger aus der ersten Suche zu verwenden kann bei gleich langen Alternativen einen anderen Pfad ergeben.

Die Komponentenbewertung erhält außerdem den Summationsmodus des Referenzinterpreters. Python 3.12 und neuer kompensieren Float-Summen, ältere Versionen addieren gewöhnlich. Der Adapter erkennt dies mit einer festen positiven Testsummation; Rust unterstützt beide Varianten. Kantenlängen sind die Float-Meterwerte der Graphkomponente. Negative oder nicht endliche Gewichte sowie überlaufende Summen werden abgelehnt. Für Pfadknoten, Mündung und Komponentenwahl gilt keine numerische Toleranz.

## Vorläufiger Ordnungsadapter

NetworkX-Teilgraphen können ihre Knoten abhängig von Komponentengröße und Python-Set-Aufbau umordnen. Selbst eine Kopie kann die Nachbarreihenfolge verändern. Diese Reihenfolge beeinflusst Gleichstände. Um keine Python-internen Hash-Tabellen in Rust nachzubauen, ist die Vergleichsgrenze zweistufig:

1. Rust erkennt die Komponenten aus den Hauptkanten und liefert ihre Knoten in BFS-Einfügereihenfolge.
2. Python rekonstruiert daraus die bestehenden NetworkX-Views und übergibt ausschließlich Knoten-/Nachbarordnung und Gewichte. Rust bewertet die Komponenten, reproduziert die Kopierordnung und bestimmt Mündung, Quelle und Pfad.

Der Adapter ruft weder Python-Komponentenerkennung noch Python-Wegsuche oder Mündungsbewertung auf; dies wird mit gesperrten Referenzfunktionen getestet. Er rekonstruiert die ausgewählte NetworkX-Kopie für die verbleibende Hydrologie. Die Reihenfolge ist ein ausdrücklich temporärer Kompatibilitätsanteil. Dies ist noch kein durchgehend nativer PBF-zu-Modell-Prozess und kein Leistungsnachweis: Zwei Workeraufrufe und JSON-Übertragungen bleiben im Komponentenvergleich. Vor einer produktiven Integration müssen dieser Adapter und die Übergaben separat ersetzt beziehungsweise abgenommen werden.

Internes Protokoll: `--main-components` akzeptiert Schema 8 mit geordneten `edges` (`nodes`, `length_m`) und antwortet mit Schema 1 und `components`. `--main-path` akzeptiert Schema 9 mit `components` (`node_order`, `adjacency`), `directed_votes` und `sum_mode` (`plain` oder `compensated`). Die Antwort hat Schema 1 mit `component_index`, `component_weight_m`, `mouth_node_id` und `path_node_ids`. IDs bleiben Integer. Versionen, Partitionen, symmetrische Adjazenz, Gewichte, Stimmen und Ausgabepfade werden geprüft. Fehler bleiben sichtbar; eine automatische Python-Wiederholung findet im Nachweis nicht statt.

## Vergleich und Rückkehr

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --backend rust --path-backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

`--backend` wählt weiterhin die Graphkonstruktion, `--path-backend` unabhängig die Hauptauswahl. `compare` prüft die jeweiligen nativen Ergebnisse gegen Python und führt mit dem Python-Ergebnis fort. Beide Optionen haben den Standard `python`; Referenzen dürfen ausschließlich damit neu aufgezeichnet werden. Auf Komponentenebene steht `select_main_path(result, backend=..., rust_command=...)` bereit; für Modellvergleiche `build_river_model(..., path_backend=..., rust_command=...)`. Der reguläre Build bekommt noch keine neue Backend-Option und verwendet weiterhin Python.

`tests/test_main_path_rust.py` prüft alle acht eingefrorenen Fälle mit Python- und Rust-Graphen, sechs echte PBF-/Modellfälle, größere und kleinere getrennte Komponenten, gleich schwere Komponenten, Kreisläufe, Nullgewichte, Gegenrichtungen, externe Richtungsstimmen, kürzere Seitenverbindungen, große IDs und 80 reproduzierbar variierte gewichtete Graphen. Ausgaben und Modellreihenfolgen bleiben unverändert. Fehlerhafte Protokolle und der explizite Python-Fallback sind abgedeckt. Die native CI prüft zusätzlich Python 3.10, 3.12 und 3.14, weil Summation und NetworkX-Ordnungsverhalten Teil des Übergangsvertrags sind.

Entfernungen auf dem ausgewählten Hauptpfad und Terminalkontext haben nun einen [separaten nativen Vergleichspfad](stem-migration.md). Die Richtungskorrektur erfolgt dabei vor der Distanzzuordnung. Eine Standardumschaltung oder Entfernung von Python benötigt weiterhin reale Build-Abnahme und einen durchgehend geprüften Übergabepfad.
