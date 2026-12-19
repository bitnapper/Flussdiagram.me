# Native Kreuzungserkennung

Die Kreuzungserkennung für Brücken und Aquädukte ist eine separat auswählbare
Rust-Grenze. `find_crossings(..., backend="python")` bleibt Standard und expliziter
Fallback. `rust` verwendet den Worker; `compare` prüft die vollständige Ereignisliste
gegen Python und bricht bei abweichender Klassifikation, Ordnung oder Kilometerzahl
ab. Workerfehler führen zu einem Fehler, nicht zu einem verdeckten Backendwechsel.
Der Regional-Build und die Darstellung werden damit nicht umgestellt.

## Vertrag

Der Worker erhält mit `--crossings` Schema 14: Nodes, geordnete Ways samt Tags,
Haupt-Way-IDs und geordnete Hauptpfadsegmente mit Startdistanz und WGS84-Länge.
Unbekannte Felder, doppelte Objekt-IDs, fehlende Segmentendpunkte und nicht endliche
Zahlen sind ungültig. Fehlende Nodes in kreuzenden Ways werden wie in Python
übersprungen. Die Antwort verwendet Schema 1; der Adapter prüft Typen, bekannte
IDs, eindeutige Ereignisse, Way-Reihenfolge, Labels und Kilometerpräzision.

Rust übernimmt die Tagklassifikation, lokale Schnittpunktrechnung, Ausschlüsse
und die Auswahl des kleinsten auf fünf Dezimalstellen gerundeten Kilometerwerts
pro Way. Die erste Schnittstelle eines Ways ist nicht zwangsläufig die gewählte.
Ereignisse behalten die Einfügereihenfolge der Ways; gemeinsame Knoten und
Schnittpunkte innerhalb der bisherigen Endpunkttoleranz erzeugen keine geometrisch
bestätigte Brücke. Die Culvert-Ausnahme und die bestehende Unterscheidung zwischen
Tag-Präsenz und nicht leerem Tag-Wert bleiben erhalten.

Die Rundung verwendet Dezimalformatierung des exakten binären Eingabewerts. Eine
Multiplikation mit 100000 vor binärer Ganzzahlrundung kann anders runden und wird
nicht verwendet. `compare` verlangt exakt gleiche ausgegebene Kilometerwerte;
der Nachweis vergleicht Ereignisse, nicht ungerundete Schnittpunktanteile.

Zwei Übergangsarbeiten bleiben ausdrücklich im Python-Adapter: Unicode-
`strip().lower()` für das Tunnel-Tag und `GEOD.inv` für die WGS84-Segmentlänge.
Die Kreuzungserkennung verwendet auch bisher diese Länge, nicht eine eventuell
gekürzte Graphkantenlänge. Die numerische Grundlage wird hier nicht gleichzeitig
ersetzt. Vor vollständiger Python-Ablösung müssen diese Übergänge separat
abgenommen und die Workeraufrufe in den gemeinsamen nativen Datensatz integriert
werden. Der JSON-Proofadapter ist kein Plan für wiederholte produktive Vollimporte.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare --crossings-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Alle Optionen haben den Standard `python`. Neue Referenzen dürfen weiterhin nur
mit Python aufgezeichnet werden. `tests/test_crossings_rust.py` prüft 60 Fälle:
Tag-Semantik, Unicode-Culverts, Mehrfachtreffer und Way-Ordnung, fehlende/gemeinsame
Nodes, Endpunkte, parallele und zusammenfallende Geometrie, umgekehrte Pfade,
250 reproduzierbar variierte globale Kreuzungen, Rundungsgrenzen, fehlerhafte
Anfragen/Antworten und den expliziten Fallback. Gesperrte Python-Funktionen belegen,
dass native Erkennung keine Python-Schnittpunktrechnung aufruft. Acht eingefrorene
vollständige Modelle werden mit beiden Backends geprüft. Ein echter synthetischer
PBF mit Regionalfilter prüft zusätzlich native Graphkonstruktion und vollständige
Hydrologie einschließlich nachgewiesenem Brückenereignis.

Lokale Abnahme am 11.10.2026: 1.309 Python-Tests, zehn Rust-Tests, Formatprüfung
und Clippy mit Warnungen als Fehler erfolgreich.

Die acht Referenzen bleiben in jeweils drei Rust- und Vergleichsläufen unverändert.
Eingabehashes, Testquellenhash, Umgebung und Laufdaten stehen im
[Nachweisbericht](migration-proofs/crossings-reference-20261011.json).
Diese Laufdaten enthalten Workertransport und belegen keine Beschleunigung des
Regional-Builds. Die native CI prüft Python 3.10, 3.12 und 3.14.

Die darauf folgenden [Way- und Bauwerksrelationsereignisse](structure-events-migration.md)
sind separat nachgewiesen, einschließlich der Wasserflächen-Randzuordnung von Staumauern.
