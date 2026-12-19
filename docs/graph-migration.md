# Native Graphkonstruktion

Die Graphkomponente übernimmt in Rust die bisherige `build_graph`-Grenze: Haupt-Way-Zuordnung, zulässige ungetaggte Hauptmitglieder, Kanten, WGS84-Längen, Way-Zusammenführung und Richtungsstimmen. Hauptkomponente, Mündung und Hauptpfad haben nun einen [separaten nativen Vergleichspfad](main-path-migration.md); die übrige Hydrologie bleibt Python. Der Regional-Build verwendet weiterhin Python; ein Backendwechsel wird nicht automatisch vorgenommen.

## Vergleich und expliziter Fallback

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Die acht eingefrorenen Referenzen werden einschließlich des vollständigen Hydrologiemodells geprüft. `--backend compare` prüft zusätzlich Knoten-, Nachbar-, Vorgänger- und Set-Iteration gegen einen frisch berechneten Python-Graphen und gibt danach den Python-Graphen an die Hydrologie. `--backend python` ist der explizite Fallback. Rust darf die Python-Referenzen nicht neu aufzeichnen. Fehler, fehlendes Binary oder Timeout werden sichtbar abgebrochen; es gibt in diesem Nachweis keine stille Wiederholung mit Python.

Auf Komponentenebene bietet `build_graph(dataset, river_id, backend="rust", rust_command=...)` dieselbe explizite Auswahl. Dieser Adapter serialisiert kleine Referenzdatensätze und ist **keine produktive Übergabe vollständiger DACH-Daten**. Es gibt noch keine neue Backend-Option für den normalen Regional-Build und keinen Leistungsnachweis dieser Graphgrenze.

## Direkte Datensatznutzung

Der interne Modus `--pbf-graph` lädt die osmium-gefilterten Streams über den bestehenden vollständigen Importkern und baut den Graphen direkt auf demselben Rust-Datensatz. Keine vollständige JSON-Datensatzdatei und kein Python-OSM-Import liegen dazwischen. Der Testhelfer `read_pbf_graph_rust` in `tests/native_pbf_helpers.py` stellt diesen Nachweispfad bereit. Der ausgegebene Graph kann anschließend in NetworkX rekonstruiert werden; die Python-Hydrologie benötigt weiterhin den bisherigen Datensatz. Diese Rekonstruktion ist eine Vergleichsgrenze, keine abschließende Architektur für den vollständigen Rust-Build.

Internes Anfrageprotokoll: `--graph` akzeptiert Schema 6 mit `river_id`, `nodes`, `ways`, `relations`; Ways enthalten den vom Referenzinterpreter gebildeten `name_key`. `--pbf-graph` akzeptiert Schema 7 mit `river_id`, `paths`, `osmium_command`, `filters`, `casefold`, `whitespace`. Unicode-Namensnormalisierung nutzt denselben Vertrag wie der native Katalog. Die Antwort hat Schema 1 mit Knotenordnung, Kanten, Richtungsstimmen und Haupt-IDs. IDs bleiben Integer. Unbekannte Anfragefelder, doppelte Objekt-IDs und inkompatible Schemata werden abgelehnt.

Die erste Kantenorientierung und Einfügereihenfolge bleiben erhalten. Nur kanonisch sortierte Kanten auszugeben wäre unzureichend: Es würde die Nachbarreihenfolge ändern. `main_edge_order` und `main_way_parts` erhalten zusätzlich die Aufbauhistorie der Python-Sets. Letztere enthält die nativ bestimmten direkten, eingeschlossenen und ausgeschlossenen Haupt-Ways. Die Rekonstruktion führt dieselben Set-Operationen aus wie Python. Das ist erforderlich, weil die bisherige Hydrologie auch ihre Iteration beispielsweise zur Namensauswahl verwendet. Fachliche Identifikation wird dafür nicht erneut in Python ausgeführt.

## Abnahme und nächste Grenze

`tests/test_graph_rust.py` prüft die eingefrorenen Fälle, echte PBFs für Rhume/Rhumekanal, Mühlengraben, Relations- und Way-Identitäten, fehlende Nodes und große IDs. Zusätzliche Fälle prüfen überlappende Extrakte in beiden Reihenfolgen, Unicode-Namen, Gegenrichtungen, mehrfach überlagerte Kanten, nachträgliche Hauptlauf-Zuordnung, variierte Way-Reihenfolge und kollidierende Integer-Hashes. Hauptpfad, Mündung, Quelle, Ereignisse und Nebenarme müssen mit unveränderter Python-Hydrologie übereinstimmen.

WGS84-Längen stammen aus `geographiclib-rs` 0.2.7 (inverse Geodäsie nach Karney), mit festgeschriebenem Lockfile. Die bestehende absolute Toleranz bleibt 10⁻⁶ Meter je Kante beziehungsweise 10⁻⁹ Kilometer für Modellwerte. Sie wird auch nahe Polen, Datumsgrenze und antipodalen Punkten geprüft. IDs, Rollen und Reihenfolgen bekommen keine Toleranz. Das Zusatzfeature für Polygonflächen wird nicht benötigt.

Die [native Hauptauswahl](main-path-migration.md) prüft nun Komponenten, Mündung und Pfad auf diesem Graphen. Dafür bleibt vorerst ein Adapter für die bestehende NetworkX-View-Ordnung erhalten. Die jetzigen Vergleichshelfer und Python bleiben verfügbar. Eine Standardumschaltung, Cacheänderung oder Entfernung von Python erfordert weiterhin eine separate reale Abnahme.
