# Python-Referenzkorpus vor dem ersten Rust-Prototyp

Dieses Arbeitspaket bereitet die Graphgrenze aus Phase 0 des
[Migrationsplans](rust-migration.md) vor. Es stellt keinen Algorithmus um und
aktiviert kein Rust-Backend. Bestehende Python-Komponenten bleiben unverändert.

## Reproduzierbarer Offline-Lauf

Nach Installation mit `pip install -e '.[dev]'` im Repository ausführen:

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json \
  --runs 3 \
  --report build/graph-reference-python.json
```

Der Befehl lädt ausschließlich die mitgelieferten Fixtures, führt Graphaufbau
und bei geeigneten Fällen Modellbildung dreimal aus und vergleicht die Resultate
mit der eingecheckten Python-Referenz. Unterschiedliche Wiederholungsergebnisse
brechen ab. Bei Abweichung nennt er den betroffenen JSON-Pfad und endet mit
Exitstatus 1. `--check` verändert die Referenz nicht. Das lokale Report-JSON
enthält Versionsangaben, Plattform, alle Einzelzeiten und deren Median.
Es gehört nicht in den Webordner.

Neue Referenzen werden nur ausdrücklich erzeugt:

```sh
python3 scripts/check-graph-reference.py \
  --record build/graph-reference-candidate.json \
  --runs 3
```

Den Kandidaten vor Übernahme nach `tests/fixtures/graph_reference.json` fachlich
prüfen und den Diff im jeweiligen PR erklären. Ein fehlgeschlagener Vergleich
ist kein Anlass, die Referenz einfach zu aktualisieren. Das Skript akzeptiert
Referenz und Report nicht als denselben Pfad.

## Eingabe und Vergleichsvertrag

Der Eingabehash wird aus `schema_version: 1`, `river_id` und dem normalisierten
`dataset` im bestehenden Overpass-JSON-Format gebildet. JSON-Objektschlüssel
werden kanonisch sortiert; Element-, Way-Knoten- und Member-Reihenfolgen bleiben
erhalten. Alle OSM-IDs sind Ganzzahlen; der synthetische Fall enthält bewusst
`9007199254740993`, um Verluste durch Umwandlung in Gleitkommazahlen zu erkennen.

Die Referenz enthält Kanten mit geodätischer Länge, beteiligten Way-IDs und
Hauptlaufstatus, gerichtete Stimmen sowie Hauptlauf-Ways/-Kanten. Sets und
ungerichtete Kanten werden für den Vergleich sortiert. Die Einfügereihenfolge
der Graphknoten wird zusätzlich festgehalten. Fachliche Listen im vollständigen
`RiverModel.as_dict()` werden **nicht** sortiert: Hauptpfad, Ereignisse und
Anschlussrollen müssen mit der Referenz übereinstimmen.

Typen, Identitäten, Listenreihenfolge und Klassifikationen werden exakt
verglichen. Nur Kantenlängen in `length_m` erhalten eine absolute Toleranz von
`0.000001 m`, Kilometerwerte in `km`/`*_km` entsprechend `0.000000001 km`.
Diese Grenze erlaubt ausschließlich numerische Rechenabweichungen weit unter
der Darstellungsauflösung, keine geänderte Route. Koordinaten bleiben exakt;
nicht endliche Messwerte werden abgelehnt. Ein künftiges anderes Geometrieverfahren
braucht eine gesondert begründete Vergleichsregel.

## Fälle und Herkunft

| Fall | Grundlage und Umfang |
| --- | --- |
| `simple` | Bestehende synthetische einfache Fluss-Fixture, Graph und Modell. |
| `side_stream` | Bestehende synthetische Mehr-Way-Seitenlauf-Fixture, Graph und Modell. |
| `osm_relation` | Deren separat identifizierter Kanal `R901`, ohne Wikidata-Voraussetzung. |
| `rhumekanal` | Vorhandener reduzierter OSM-Ausschnitt, Identität `Q141637948`. |
| `rhumekanal_old` | Dokumentierte alte Way-Ansicht `W202939662`: Relation entfernt und vier Ways umgekehrt, wie im bestehenden Regressionstest. Kein aktueller OSM-Datenstand. |
| `muehlengraben` | Vorhandener OSM-Ausschnitt Mühlengraben/Sieber/Juessee, Graph und Modell. |
| `edge_cases` | Neue synthetische Fixture: gleichwertige Hauptwege, überlappende Kante in Gegenrichtung, fehlender Node, wiederholter Node und expliziter `side_stream`. Graph und vollständiges Modell; Lücken bleiben als QA-Fehler sichtbar. |
| `equal_paths` | Derselbe synthetische Fall ohne Way 13 mit ungültigen Segmenten; Graph und vollständiges Modell. Friert die bestehende Auswahl ein, definiert keine neue Gleichstandsregel. |

Herkunft und Reduktion der realen OSM-Fixtures stehen in
[Kanalanschlüsse](terminal-connections.md) und
[allgemeine Endanschlüsse](waterway-terminal-connections.md). Die neue
`graph_contract_edges.json` ist frei erfundene Testgeometrie und behauptet keine
OSM-Korrektur. Die eingecheckte Referenz wurde mit dem Python-Stand nach #362
erzeugt; die tatsächlichen Bibliotheksversionen jedes Prüflaufs stehen im lokalen
Report. Versionswechsel dürfen nicht automatisch eine neue Referenz erzeugen.

## Grenzen und nächste Nachweise

Der ursprüngliche synthetische Fall deckte einen `KeyError: 2` in
`attach_side_features` auf. Graphaufbau und die nachfolgende Way-Klassifikation
behandeln aufeinanderfolgende gleiche Knoten nun konsistent: Solche Selbstsegmente
werden nur für die Analyse entfernt; die OSM-Rohdaten bleiben unverändert.
Nicht aufeinanderfolgende Besuche desselben Knotens bleiben erhalten.

Eine fehlende Verbindung zwischen unterschiedlichen Knoten wird nicht repariert
oder durch eine Kante eines anderen Ways ersetzt. Bei der einzelnen Way-
Klassifikation bleibt ein solcher Kandidat ein ungeklärter `waterway_contact`,
ohne belegten Seitenlauf und ohne Rückmündung. Der QA-Fehler
`incomplete_side_stream_path` nennt den Way, die fehlenden Segmente und fehlende
Node-IDs. Auch bei unterdrücktem Mündungslabel bleibt diese Diagnose erhalten.
Der Fall `edge_cases` prüft inzwischen auch das vollständige Modell. Bei der
Erweiterung wurden alle bisherigen Graph-/Modellreferenzen unverändert geprüft;
nur das zuvor fehlende Modell dieses Falls wurde ergänzt.

Der Korpus umfasst noch nicht alle offenen realen Diagrammfälle, keine SVG-
Sichtprüfung und keine unabhängige See-Analyse. Dafür bestehen andere Regressionen;
fehlende echte Eingaben zu #290/#313/#253 und den weiteren im Migrationsplan
genannten Flüssen müssen vor Freigabe der jeweils betroffenen Komponente ergänzt
werden. Die aktuelle Wahl bei gleichen Pfadlängen wird beobachtet, nicht als
allgemein deterministische fachliche Regel freigegeben.

Die Zeiten messen Graph-/Modellaufbau inklusive Aufbau des Vergleichsobjekts
gegen bereits geladenes `OsmDataset`. PBF-Import, IPC, Export, Renderer, RAM und
Deutschland-/DACH-Gesamtlaufzeit sind nicht enthalten. Sie sind keine Aussage über
einen Rust-Vorteil. Vor dem ersten Prototyp ist weiterhin eine reale PBF-Baseline
mit identischen Dateien, Optionen und Workerzahl erforderlich, anhand der
[bestehenden Build-Metriken](render-performance.md).
