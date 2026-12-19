# Native Durchflussabschnitte aus Knoten und Punktlage

Die nächste Grenze von `find_passages` ist in Rust umgesetzt: Klassifikation
von Wasserflächen und Stromschnellen, gemeinsame Hauptpfadknoten,
Punktlage in geschlossenen Ways, Insel-Ausschluss und Bildung der
Durchflussintervalle. `backend="python"` bleibt Standard und expliziter
Fallback. `rust` führt diese Schritte nativ aus, `compare` verlangt exakt
dieselben vollständigen `RiverPassage`-Werte. Der Referenzprüfer wählt die
Grenze über `--passages-backend`. Die Auswahl gilt für Hauptpfad und
nachgewiesene Nebenrouten; der Regional-Build bleibt unverändert.

## Vertrag und native Schritte

`--passage-nodes` erhält Schema 17 mit Nodes, geordneten Ways und Relationen,
Pfadpositionen samt unveränderten Distanzen, ausgewählten Kandidaten-IDs und
bereits unterdrückten Relationsmitglieds-Ways. Members ohne Way-Typ oder
Referenz werden für die Knotenstufe wie bisher ausgelassen; bekannte Ways
werden unabhängig von ihrer Rolle für den topologischen Randkontakt verwendet.
Nur die Rolle `inner` bestimmt den Insel-Ausschluss bei der Punktlage.

Rust erhält keine vorkalkulierten Treffer oder Intervalle. Es übernimmt:

- Wasserflächenklassifikation mit Ausschluss von Flussbett-/Riverbank-Flächen.
- Relationsmitgliedsunterdrückung einschließlich vorbereiteter Kandidaten;
  ein unterdrückter Way mit `waterway=rapids` bleibt als lineares Merkmal erhalten.
- Geordnete, eindeutige Randtreffer aus Außen- und Innen-Ways.
- Die bestehende Bounding-Box-Prüfung und exakt dieselbe Ray-Casting-Rechnung
  für geschlossene, vollständige Außen- und Innen-Ways. Offene oder unvollständige
  Ringe liefern weiterhin keine enthaltenen Knoten.
- Insel-Ausschluss für enthaltene Knoten; ein echter topologischer Randknoten
  eines inneren Rings bleibt wie bisher ein Treffer.
- Stabile Distanzsortierung, untere/obere Randknoten, Kilometergrenzen,
  Trefferliste, Namen und Herkunftsmethode. Nullintervalle bleiben unrepräsentiert.

Wiederholte Pfadknoten sind zulässig, wenn ihre Distanz identisch ist.
Ihre letzte Pfadposition bestimmt wie beim bisherigen `main_index` die Ordnung
bei Gleichständen. Die anschließende stabile Sortierung nach Distanz erhält
diese Reihenfolge. Doppelte Relationsmitglieder und fehlende geometrische
Nodes ändern keinen topologischen Randkontakt. Eine geometrisch ungültige
Fläche wird in dieser Stufe nicht vorsorglich korrigiert: ausreichende Knoten-
Treffer haben wie bisher Vorrang vor der späteren Polygonvalidierung.

Die Antwort verwendet Schema 1 mit einem Plan je geeignetem Objekt in
Relations-/Way-Reihenfolge. Ein Plan enthält entweder den nativen Abschnitt
oder die ausdrückliche Anforderung der Polygonstufe. Der Adapter prüft
Vollständigkeit, Objektidentität, Reihenfolge, Namen, Arten, Trefferordnung,
Randknoten, endliche Kilometerwerte und die Auswahl der Polygonstufe.
Unbekannte Felder/Versionen, doppelte Objekt- oder Kandidaten-IDs, unbekannte
Kandidaten, nicht endliche Koordinaten/Distanzen und inkonsistente wiederholte
Pfadpositionen werden abgelehnt. Workerfehler bleiben Fehler.

## Getrennte Polygonstufe

Dieser Knotennachweis ersetzt für sich allein **noch nicht** die vollständige Polygongeometrie von
`find_passages`. Die [native Polygonstufe](passage-polygons-migration.md) ist inzwischen unabhängig mit `--polygons-backend` auswählbar. Die folgenden Python-Grenzen beschreiben den weiterhin voreingestellten Polygonpfad. Wenn Knotentreffer keinen positiven Abschnitt ergeben,
bleiben `_relation_polygon` und `_passage_from_polygon` in Python/Shapely:
Ringzusammensetzung, Validität, Polygonisierung, Vereinigungen, Differenzen,
Schnittstücke und Projektion ihrer Endpunkte auf Pfadsegmente. Ein einfaches
Wasserflächen-Way benötigt dafür weiterhin vollständige Nodes.

Der Plan bezeichnet diese Fälle ausdrücklich mit `needs_polygon`; ein Fehler
des Rust-Workers löst keine versteckte Python-Wiederholung aus. Die bestehende
Quellflächen-Ausnahme und abschließende Abschnittssortierung werden in Python
auf die vollständig zusammengesetzten Ergebnisse angewendet. Die Polygonstufe
läuft auch für später ausgeschlossene Quellflächen wie bisher, sodass ihre
Fehler nicht verdeckt werden. Die fertigen Abschnitte behalten ihre Reihenfolge
und bleiben Eingabe für die bereits separat nachgewiesene Staumauerzuordnung.

Dieser Adapter überträgt für den getrennten Nachweis einen vollständigen
Datensatz. Die native Punktlage verwendet Flächen-Envelopes, aber noch keinen
eigenen räumlichen Suchindex. Die Laufdaten einschließlich Workertransport
belegen keine Regional-Build-Beschleunigung. Produktiv sollen die Komponenten
auf einem gemeinsamen nativen Datensatz arbeiten; Python wird erst nach
separater Integration und realer Build-Abnahme ersetzt.

## Nachweis und nächste Grenze

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen nur mit Python aufgezeichnet werden. Die Tests decken
Außen-/Innenringe, tatsächliche innere Randknoten, geteilte offene Ringe,
fehlende Referenzen, unbekannte Rollen, doppelte Members und Pfadpositionen,
Grenzpunkte einschließlich benachbarter IEEE-754-Werte, große IDs, Gleichstände,
Quellflächen, Stromschnellen und beschädigte Anfragen/Antworten ab. Vorbereitete
Kandidaten werden an vollständigen und verkürzten Nebenrouten verglichen.
100 reproduzierbare Flächenlayouts prüfen den gesamten gemischten Detektor.
Gesperrte Python-Treffer-/Punktlagefunktionen belegen die native Ausführung;
ein separater Test belegt die weiterhin aktive Polygon-Übergangskomponente.
Vier tatsächlich kodierte PBFs prüfen geschlossene Wasserflächen, Inseln,
geteilte Relationsringe und einen Durchfluss ausschließlich zwischen Pfadknoten.

Lokale Abnahme am 12.10.2026: 1.600 Python-Tests einschließlich 123 neuer Tests,
14 Rust-Tests, Formatprüfung, Clippy mit Warnungen als Fehler und Wheel-Installation
erfolgreich. Acht eingefrorene vollständige Modelle bleiben in jeweils drei
nativen und Vergleichsläufen unverändert. Der Juessee auf der Nebenroute des
Mühlengrabens ist zusätzlich als ausdrücklicher nativer Aufruf mit vorbereiteten
Kandidaten nachgewiesen.

Laufdaten, Eingabehashes, Quellhashes und Umgebung stehen im
[Nachweisbericht](migration-proofs/passage-nodes-reference-20261012.json).
Die native CI prüft Python 3.10, 3.12 und 3.14.

Der separate [GEOS-/Polygon-Nachweis](passage-polygons-migration.md) deckt inzwischen Ringzusammensetzung, Inseln, Randkontakte, ungültige/unvollständige Polygone und Schnitt-/Projektionswerte ab. Die [Quell-/Mündungsflächenwahl](terminal-waterbodies-migration.md) ist ebenfalls separat nachgewiesen; auch [Quellzusammenflüsse und Quellbeschreibung](source-classification-migration.md) sind inzwischen nachgewiesen. Auch die [gerichteten Endpunktanschlüsse](endpoint-connections-migration.md) sind separat nachgewiesen; die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ebenso. Terminalkontext-Zuordnungen folgen als nächste Grenze. Shapely bleibt wegen der übrigen Python-Geometriekomponenten im Installationsweg.
