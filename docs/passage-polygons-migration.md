# Native Polygonstufe für Durchflussabschnitte

`polygon_passage` übernimmt Ringzusammensetzung, Polygon-Schnittoperationen und die Projektion der Schnittstücke auf Pfadsegmente in Rust. `backend="python"` bleibt Standard und expliziter Fallback; `rust` führt die Geometrie im Worker aus, `compare` verlangt exakt gleiche vollständige `RiverPassage`-Werte. Der Referenzprüfer wählt die Stufe unabhängig mit `--polygons-backend`. Zusammen mit `--passages-backend rust` braucht die Durchflussabschnittserkennung keine Python-Geometrieausführung mehr. Vorbereitete Kandidaten, Quellflächen-Ausnahme und abschließende Sortierung bleiben im bisherigen Adapter; der Regional-Build wird nicht umgeschaltet.

## Geometrievertrag

`--polygon-passages` erhält Schema 18 mit GEOS-Library und vollständiger C-API-Version, unveränderten Nodes und Way-Knotenfolgen, Pfadpositionen samt Distanzen sowie einem Way- oder Relationsziel. Das Ziel enthält seine Tags und unveränderte Mitgliedsreihenfolge. Die Antwort verwendet Schema 1 mit der geprüften GEOS-Version und einem Abschnitt oder `null`.

Die native Stufe erhält weder fertige Polygone noch Schnittstücke, WKB aus Shapely oder vorkalkulierte Projektionswerte. Rust übernimmt:

- Aufbau einfacher geschlossener Way-Polygone aus den ursprünglichen Koordinaten.
- Polygonisierung geordneter Außen-/Innen-Ways einer Relation, Vereinigung der Außenpolygone und Abzug der vereinigten Innenpolygone.
- Die bisherigen Rollenregeln der Polygonstufe: fehlende/leere Rolle ist `outer`, unbekannte Rollen werden ignoriert, Nicht-Way-Mitglieder verhindern die Zusammensetzung. Diese Regeln bleiben ausdrücklich von der vorgelagerten topologischen Trefferstufe getrennt.
- Unvollständige Ways, fehlende Referenzen auf Ways, ungeschlossene Ringsammlungen, leere und ungültige Polygone wie in der Referenz. Eine fehlende Mitgliedsreferenz bei einer bekannten Rolle bleibt ein Fehler. Es gibt keine zusätzliche Reparatur, Präzisionsrasterung oder vorsorgliche Knotenzusammenführung.
- Schnitt jedes relevanten Pfadsegments mit dem Polygon und Abzug der Polygonbegrenzung. Reine Berührungen und Wege ausschließlich entlang des Randes liefern keinen Abschnitt.
- Projektion der Endpunkte positiver LineString-Schnittstücke auf das ursprüngliche Segment, Interpolation mit den unveränderten Pfaddistanzen und Wahl der äußeren Kilometergrenzen. Gleichstände behalten Pfad- und Schnittstückreihenfolge.
- Geordnete, inklusive Polygonbegrenzung abgedeckte Pfadknoten, Labels, Wasserart, Objektidentität und `polygon_intersection` als Herkunft.

Mehrfachdurchflüsse werden wie bisher zu einem äußeren Intervall desselben Objekts zusammengefasst. Wiederholte Pfadknoten bleiben in der Trefferliste erhalten. Auch bei nicht monotonen Distanzen bleiben die bisherigen Randknoten und Gleichstände erhalten. Eine geometrisch positive Durchquerung mit konstanten Pfaddistanzen kann wie bisher ein Null-Kilometerintervall liefern; diese Stufe verwirft es nicht nachträglich. WGS84-Längen werden hier nicht neu berechnet: GEOS liefert den planaren Segmentanteil, die übergebenen physischen Pfaddistanzen liefern die Kilometerwerte.

## GEOS-Runtime und Speicherbesitz

Für den Vergleich verwendet der Adapter bevorzugt die mit der installierten Shapely-Version ausgelieferte GEOS-C-Library. Bei einer Installation ohne gebündelte Library wird der Systemname aufgelöst. Mehrdeutige gebündelte Libraries werden abgelehnt. Die vom Worker geladene vollständige GEOS-C-API-Version muss mit Shapely übereinstimmen; fehlende Libraries/Symbole, abweichende Versionen oder GEOS-Fehler bleiben Fehler und lösen keinen verdeckten Backendwechsel aus. Der aktuelle Proofadapter unterstützt POSIX; die lokale Abnahme und CI laufen unter Linux. Andere Systeme und eine eigenständige Runtime-Verteilung benötigen eine separate Abnahme.

Bei gebündelten Linux-Runtimes lädt Rust die eindeutig benannte benachbarte GEOS-Core-Library zuerst und hält sie bis nach der C-Library-Freigabe. Damit funktionieren auch Wheels ohne nutzbaren relativen Suchpfad; mehrere passende Core-Libraries werden abgelehnt. Ein Regressionstest deaktiviert den `$ORIGIN`-Pfad einer kopierten Runtime und prüft sowohl erfolgreiche Ausführung als auch den Fehler bei fehlender Core-Library.

Rust lädt die C-API dynamisch über das gepinnte `libloading = 0.8.9`. Der Build braucht weder GEOS-Header noch eine statische GEOS-Verknüpfung. Andere Worker-Modi laden GEOS nicht. Der reine Python-Installationsweg verlangt weiterhin weder Rust-Binary noch Compiler; Shapely bleibt wegen der übrigen Python-Geometriekomponenten eine bestehende Abhängigkeit.

Der kleine C-API-Wrapper hält Library und Funktionszeiger gemeinsam. Geometrien besitzen ihre GEOS-Objekte, borgen ihren Context und zerstören sich vor dessen Freigabe. Contexts sind weder `Send` noch `Sync`. Reader und Context werden auch auf Fehlerpfaden freigegeben; eine stabile Callback-Ablage nimmt GEOS-Fehlermeldungen entgegen. Eingabegeometrien werden in Rust als exaktes 2-D-f64-WKB aufgebaut. Das vermeidet gerundete WKT-Koordinaten und mehrdeutige Besitzübergaben bei C-Konstruktoren. Aus Collections gelesene Schnittstücke werden vor unabhängiger Verwendung geklont. GEOS verarbeitet damit dieselben Koordinaten und Operationen wie die bisherige Shapely-Stufe.

Die API-Signaturen und Besitzregeln folgen der [GEOS-C-API-Dokumentation](https://libgeos.org/usage/c_api/) und dem [C-Header](https://libgeos.org/doxygen/geos__c_8h.html). Ungültige Schemata, unbekannte Felder, doppelte Node-/Way-IDs, nicht endliche Koordinaten/Distanzen und inkonsistente wiederholte Pfadpositionen werden abgelehnt. Der Adapter prüft Version, Objektidentität, Art, Label, endliche Kilometergrenzen, Pfad-Randknoten, Herkunft und Trefferreihenfolge einschließlich zulässiger Wiederholungen. Ein Vergleichsfehler verändert keine Eingabedaten.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare --polygons-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin nur mit Python aufgezeichnet werden. Lokale Abnahme am 12.10.2026: 1.730 Python-Tests einschließlich 130 neuer Tests, 15 Rust-Tests, rustfmt, Clippy mit Warnungen als Fehler und Wheel-Installation erfolgreich. Acht eingefrorene vollständige Modelle bleiben in jeweils drei nativen und Vergleichsläufen unverändert. Die neue Testsuite prüft 35 Geometriefälle in Rust und im Vergleichsmodus, 100 variierte Flächenlayouts, defekte Anfragen/Antworten und strikte Runtimefehler. Vier tatsächlich kodierte PBFs prüfen geschlossene Flächen, Inseln, geteilte Ringe und Durchfluss ausschließlich zwischen Pfadknoten. Gesperrte Python-Polygonisierung, Polygonkonstruktion und Schnittfunktionen belegen die native Ausführung, auch für den vollständigen gemischten Durchflussdetektor.

Laufdaten, Eingabe-/Quellhashes, GEOS-Version und Runtime-Dateihashes stehen im [Nachweisbericht](migration-proofs/passage-polygons-reference-20261012.json). Die native CI prüft Python 3.10, 3.12 und 3.14 und verwendet jeweils die dort installierte Referenz-Runtime.

## Verbleibende Grenzen

Dieser getrennte Workeraufruf ist ein Paritätsnachweis, keine produktive Build-Integration oder Beschleunigungszusage. Er überträgt noch einen vollständigen Datensatz und hat keinen gemeinsamen nativen Geometriecache oder räumlichen Suchindex. Produktiv sollen die Komponenten einen gemeinsamen nativen Datensatz und GEOS-Context verwenden. Übrige gerichtete Anschlussentscheidungen und Hydrologie, Flächenmetadaten über `AreaIndex`, vorbereitete Kandidaten und die finale Modellzusammensetzung bleiben zunächst Python. Die generische Python-Funktion `_relation_polygon` wird außerhalb dieser Durchflussgrenze weiterhin benötigt. Shapely wird daher noch nicht entfernt.

Die [Quell-/Mündungsflächenwahl](terminal-waterbodies-migration.md) ist inzwischen als eigene native Grenze mit ihren Ring-, Randkontakt- und Identitätsregeln nachgewiesen. Auch die [Quellzusammenflüsse und Quellbeschreibung](source-classification-migration.md) sind inzwischen nativ nachgewiesen. Auch die [gerichteten Endpunktanschlüsse](endpoint-connections-migration.md) sind separat nachgewiesen; die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ebenso. Terminalkontext-Zuordnungen folgen als nächste Grenze.
