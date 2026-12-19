# Native abschließende Staumauerzuordnung

`snap_dams_to_passage_boundaries` besitzt eine unabhängig wählbare Rust-Grenze.
`backend="python"` bleibt Standard und expliziter Fallback. `rust` führt die
Auswahl nativ aus; `compare` verlangt exakt gleiche Ereignisse einschließlich
Kilometerwerten, Herkunft und unveränderter übriger Felder. Im Referenzprüfer
heißt die Auswahl `--dam-backend`. Der Regional-Build bleibt unverändert.

## Vertrag

`--dam-boundaries` erhält Schema 16: geordnete Ereignisse mit Typ und
Trefferknoten sowie geordnete Durchflussabschnitte mit Objektidentität,
unterem Randknoten und Kilometergrenzen. Geometrie und der gesamte OSM-Datensatz
werden für diese Grenze nicht benötigt. Die Antwort verwendet Schema 1 und
enthält geordnete Paare von Ereignis- und Abschnittsindizes.

Nur Ereignisse mit `kind="dam"` und mindestens einem gemeinsamen unteren
Randknoten werden geändert. Unter allen Kandidaten entscheiden Abschnittslänge,
Objekttyp und OSM-ID in dieser Reihenfolge. Bei vollständigem Gleichstand gilt
der erste Kandidat: zuerst die Reihenfolge der Trefferknoten des Ereignisses,
dann die Einfügereihenfolge der Abschnitte am jeweiligen Randknoten. Mehrere
Durchflüsse derselben Wasserfläche bleiben eigenständige Abschnitte; doppelte
Trefferknoten ändern die Auswahl nicht. Alle vorhandenen Abschnittsarten werden
wie in Python berücksichtigt, einschließlich Stromschnellen.

Das Ereignis erhält den unteren Kilometerwert, `passage_downstream_boundary`
und die ausgewählte Wasserflächenidentität. Trefferknoten, Trefferintervall,
Label, Ereignisidentität, Nebenlaufangaben und Ereignisordnung bleiben erhalten.
Node-, Way- und Relationsereignisse benutzen denselben Vertrag. Direkte
Node-Ereignisse haben im bisherigen Modell keine Trefferknoten und bleiben
daher auch dann unverändert, wenn ihre Node-ID auf einer Abschnittsgrenze liegt.
Bereits
vorhandene Herkunftsangaben werden bei einem Treffer wie bisher ersetzt;
Ereignisse ohne Treffer bleiben vollständig unverändert.

Ungültige Versionen, unbekannte Felder, unzulässige Objekttypen, nicht endliche
Kilometerwerte oder Abschnittslängen, umgekehrte Intervalle und IDs außerhalb
vorzeichenbehafteter 64-Bit-Ganzzahlen werden abgelehnt. Doppelte Objekt-IDs und
Trefferknoten sind hier ausdrücklich zulässig. Der Adapter verlangt genau eine
geordnete Aktualisierung je betroffenem Ereignis und prüft deren Randkontakt.
Die vollständige Antwort wird vor jeder Änderung validiert. Auch bei
Vergleichsabweichungen bleiben die übergebenen Ereignisse unverändert.
Workerfehler sind Fehler; es gibt keinen verdeckten Backendwechsel.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare --dam-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin nur mit Python aufgezeichnet werden. Die neue
Testsuite prüft stabile Gleichstände, wiederholte Wasserflächen-IDs, große IDs,
Nullintervalle, unveränderte Zusatzfelder, 100 reproduzierbare variierte
Ereignis-/Abschnittsmengen, gesperrte Python-Ausführung sowie beschädigte
Anfragen und Antworten. Drei tatsächlich kodierte PBFs prüfen Node-, Way- und
Relationsstaumauern im vollständigen Hydrologiemodell. Die acht eingefrorenen
Modelle werden separat mit Rust und im Vergleichsmodus geprüft. Die native CI
führt diese Tests auf Python 3.10, 3.12 und 3.14 aus.

Lokale Abnahme am 12.10.2026: 1.477 Python-Tests einschließlich 66 neuer Tests,
12 Rust-Tests, Formatprüfung und Clippy mit Warnungen als Fehler erfolgreich.
Alle acht eingefrorenen Modelle stimmen in jeweils drei nativen und
Vergleichsläufen überein.

Laufdaten und Eingabehashes stehen im
[Nachweisbericht](migration-proofs/dam-boundaries-reference-20261012.json).
Die Messungen schließen den Workertransport ein und belegen keine
Beschleunigung eines Regional-Builds.

## Verbleibende Grenzen

Die Knoten-/Punktlageerkennung von `find_passages` besitzt einen [eigenständigen nativen Nachweis](passage-nodes-migration.md). Die [native Polygonstufe](passage-polygons-migration.md) ist inzwischen ebenfalls separat nachgewiesen. Die [Quell-/Mündungsflächenwahl](terminal-waterbodies-migration.md) ist ebenfalls separat nachgewiesen. Die [Quellklassifikation](source-classification-migration.md) ist inzwischen ebenfalls separat nachgewiesen. Auch die [gerichteten Endpunktanschlüsse](endpoint-connections-migration.md) sind separat nachgewiesen. Die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ist ebenfalls separat nachgewiesen. Terminalkontext-Zuordnungen, weitere Flächenmetadaten und verbleibende geodätische Adapterarbeiten bleiben die nächsten Grenzen.

Die produktive Integration soll die nativen Komponenten auf einem gemeinsamen Datensatz ausführen. Dieser getrennte Workeraufruf dient dem Paritätsnachweis; Python wird erst nach gesonderter Integrations- und realer Build-Abnahme ersetzt.
