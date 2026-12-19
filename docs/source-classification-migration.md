# Native Quellzusammenflüsse und Quellbeschreibung

`find_source_formation` und `describe_source` können die Klassifikation in Rust ausführen. `backend="python"` bleibt Standard und expliziter Fallback. `rust` führt die Entscheidung im Worker aus; `compare` verlangt exakt gleiche Quelläste, verbrauchte Ast-Way-IDs, geordnete Kandidaten, Ablehnungsgrund und vollständige `RiverSource`-Werte. `build_river_model` und der Referenzprüfer wählen beide Funktionen gemeinsam über `sources_backend` beziehungsweise `--sources-backend`. Die Quell-/Mündungsflächenwahl bleibt unabhängig über `waterbodies_backend` wählbar. Der Regional-Build wird nicht umgeschaltet.

## Benannte Quellzusammenflüsse

`--source-formation` erhält Schema 20: Quellknoten-ID, unveränderten Flussnamen, Ziel-Wikidata-ID, rohe Astmerkmale sowie Way-/Relations-Tags. Die Antwort verwendet Schema 1 mit `source_branches`, sortierten `consumed_way_ids`, geordneten `candidates` und `rejected_reason`. Rust erhält keine vorberechneten Gruppen oder gefalteten Astnamen.

Die native Stufe übernimmt die bisherigen Regeln:

- Nur Zuflüsse und Transfers mit Rolle `destination`, die am Quellknoten enden und keinen Wiedereintritt haben, werden berücksichtigt.
- Die Way-ID-Menge eines Asts stammt aus `way_ids`; eine leere Liste fällt auf `way_id` zurück. Duplikate werden entfernt. Die erste nicht leere Wikidata-ID in numerisch sortierter Way-Reihenfolge wird verwendet; eine nicht leere Relations-Wikidata-ID hat Vorrang. Das direkte Wikidata-Feld des Astobjekts ersetzt diese OSM-Metadatenauswahl nicht.
- Ein Ast mit Ziel-Wikidata-ID oder casefold-gleichem Zielnamen kennzeichnet eine Fortsetzung und verhindert den Zusammenfluss. Die Prüfung kommt vor dem Überspringen unbenannter Äste. Auch das bestehende Verhalten `None == None` für eine fehlende Ziel-ID bleibt erhalten.
- Astfragmente mit Relations-ID werden nach dieser ID gruppiert, auch wenn die Relation im Datensatz fehlt. Ohne Relations-ID wird der casefold-gleiche Name zur Gruppenidentität.
- Der erste passende Ast einer Gruppe bestimmt Name, repräsentativen Way, Relation, Wikidata-ID, Ziel, Wasserwegtyp und Seite. Spätere Fragmente erweitern nur die Way-Menge und die Menge verbrauchter repräsentativer Ast-Ways. Unterschiedliche spätere Namen oder Metadaten überschreiben die ersten Werte nicht.
- Kandidaten behalten die erste Gruppen-Einfügeposition. Ein Zusammenfluss benötigt mindestens zwei Gruppen und mindestens zwei unterschiedliche gefaltete Namen. Bei einer Fortsetzung bleiben die übrigen Kandidaten sichtbar, aber die Auswahl und die verbrauchten IDs leer.
- Ausgewählte Quelläste werden stabil nach Seite (`left`, unbekannt/leer, `right`), gefaltetem Namen und repräsentativer Way-ID sortiert. Verbraucht werden die ursprünglichen repräsentativen Ast-Way-IDs, nicht automatisch sämtliche Way-IDs der zusammengefassten Geometrie.

Für Unicode wird die vorhandene interpreterabhängige Casefold-Tabelle als datenunabhängige Konfiguration übertragen. Rust wendet sie selbst auf die ursprünglichen Zeichen an, einschließlich Erweiterungen wie `ß → ss` und `İ → i` mit kombinierendem Punkt. Es gibt kein Trimmen, keine Leerzeichennormalisierung und keine zusätzliche Unicode-Normalform. Damit bleiben etwa vorangestellte/nachgestellte Leerzeichen und vorgefertigte gegenüber kombinierenden Schreibweisen unterscheidbar. Die vollständige Tabelle ist im Python-Adapter zwischengespeichert; Datensätze und Entscheidungen werden dadurch nicht gecacht.

## Quellbeschreibung

`--source-description` erhält Schema 21 mit Endknoten-ID, ursprünglichen Node-Tags, den Identitäts-/Metadatenfeldern einer bereits ausgewählten Quellfläche und der Existenz bereits ausgewählter Quelläste. Diese Eingangswerte stammen aus den vorgelagerten Topologie- und Flächenentscheidungen; der Adapter überträgt keinen berechneten Quelltyp. Schema 1 antwortet mit einem vollständigen `RiverSource`.

Die Priorität bleibt unverändert:

| Eingang | Beschreibung und Herkunft |
| --- | --- |
| Ausgewählte Quelläste vorhanden | `confluence`, Quellknoten-ID; keine übernommenen Node-Namen oder Node-Wikidata-ID |
| Sonst ausgewählte Quellfläche | `source_area`; Objektart, ID, Name, Wasser-/Feuchtgebietsart und Wikidata-ID der Fläche |
| Sonst `natural=spring` oder `hot_spring` | `spring`; Node-Identität, Node-Name und Node-Wikidata-ID; Subtyp aus nicht leerem `spring:type`, sonst `natural` |
| Sonst nicht leerer Node-Name | `named_source` mit Node-Metadaten und leerem Subtyp |
| Sonst | `point` mit Node-Metadaten und leerem Subtyp; leere Namen/Wikidata-Strings bleiben als solche erhalten |

Der Springname bleibt der Name des Quellknotens; er wird nicht aus dem Flussnamen abgeleitet. Die bestehende nachgelagerte Überschreibung für einen Quelldonor bleibt Python und verwendet weiterhin das unveränderte Ergebnis dieser Grenze als Ausgangspunkt.

## Fehlervertrag und Nachweis

Unbekannte Schemata/Felder, doppelte Way-/Relations-Metadatenobjekte, falsche ID-/Flagtypen und ungültige Casefold-Schlüssel werden abgelehnt. Der Adapter prüft exakte Antwortfelder, echte Integer-IDs, sortierte eindeutige Way-Mengen, Gruppeneindeutigkeit, Kandidatenmitgliedschaft, Metadatenherkunft, Quellast-Reihenfolge und verbrauchte IDs. Quellbeschreibungen müssen zu den ursprünglichen Node-/Flächenwerten und zur Priorität passen. Fehler und Vergleichsabweichungen bleiben Fehler und verändern die Eingaben nicht; es gibt keinen versteckten Backendwechsel.

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare --polygons-backend compare \
  --waterbodies-backend compare --sources-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin nur mit Python aufgezeichnet werden. Lokale Abnahme am 12.10.2026: 2.183 Python-Tests einschließlich 179 neuer Tests, 19 Rust-Tests, rustfmt, Clippy mit Warnungen als Fehler und Wheel-Installation erfolgreich. 36 Quellzusammenflussfälle und 18 Beschreibungsfälle werden jeweils in Rust und im Vergleichsmodus geprüft. Ein zusätzlicher großer Vergleich deckt sämtliche Casefold-Einträge der lokalen Python-Version ab; 100 reproduzierbar gemischte Ast-/Seitenreihenfolgen prüfen die ersten Gruppenmetadaten und die stabile Endreihenfolge. Gesperrte Python-Klassifikatoren belegen native Ausführung, auch innerhalb eines vollständigen Modells.

Fünf tatsächlich kodierte PBFs prüfen Zusammenfluss, Fortsetzung, heiße Quelle, Quellfläche und Unicode-Quellnamen mit vollständiger Modellparität. Acht eingefrorene Modelle bleiben in jeweils drei Läufen mit allen bisherigen nativen und allen Vergleichsstufen unverändert. Eingabe-/Quellhashes, Workerhash, Unicode-Version und Tabellenhash sowie Laufberichte stehen im [Nachweisbericht](migration-proofs/source-classification-reference-20261012.json). Die native CI prüft Python 3.10, 3.12 und 3.14.

## Verbleibende Grenzen

Die Übergangsstufe verwendet weiterhin eigene Workeraufrufe. Für Quellzusammenflüsse werden Way-/Relations-Metadaten und bereits ausgewertete Astmerkmale übertragen, für die Beschreibung nur die benötigten Endpunktdaten. Das ist ein Paritätsnachweis, keine produktive Build-Integration oder Beschleunigungszusage. Im späteren gemeinsamen nativen Datensatz sollen die separaten Übergaben entfallen.

Die [gerichtete Mündungsgewässerwahl samt Uferseite und Quellfortsetzung](endpoint-connections-migration.md) ist inzwischen separat nativ nachgewiesen. Auch die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ist separat nachgewiesen. Terminalkontext-Überschreibungen, Nebenastzuordnung, `AreaIndex`, vorbereitete Durchflusskandidaten und finale Modellzusammensetzung bleiben Python. Als nächste fachliche Grenze folgt die Terminalkontext-Zuordnung von Quell- und Mündungsbeschreibungen. Die Python-Referenzen bleiben bis zu einer getrennt abgenommenen produktiven Integration erhalten.
