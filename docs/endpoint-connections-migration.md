# Native gerichtete Endpunktanschlüsse

Die gerichtete Mündungsgewässerwahl nach der stehenden Flächenauswahl und die Erkennung einer eindeutigen Fortsetzung oberhalb der Quelle können in Rust ausgeführt werden. `connections_backend="python"` bleibt Standard und expliziter Fallback. `rust` berechnet die Auswahl im Worker, `compare` verlangt exakt gleiche vollständige `MouthReceiver`-Werte einschließlich Uferseite, Wikidata-/Flussidentität und Anschlussart. `build_river_model` und der Referenzprüfer wählen beide Grenzen gemeinsam über `connections_backend` beziehungsweise `--connections-backend`. Der Regional-Build wird nicht umgeschaltet.

## Grenze und Protokoll

Der Modus `--endpoint-connections` erhält Schema 22 mit `mode` (`mouth` oder `source`), unveränderter Pfadfolge, sortierten eindeutigen Haupt-Way-IDs, ursprünglichen Koordinaten, Way-Knotenfolgen, Objekt-Tags, Relationsmitgliedschaften und optionalem Relationsindex sowie Way-Fluss-ID-Zuordnungen. Es werden keine ausgewählten Relationskandidaten, Uferseiten oder vorbereiteten Anschlussentscheidungen übertragen.

Für Relationsmitglieder wird neben der wie in `waterway_relation_index` ganzzahlig normalisierten Referenz die direkte numerische Referenz bewahrt. Der abschließende Relationskontakt der Mündungswahl verwendet weiterhin die ursprüngliche Dictionary-Schlüsselsemantik: Eine Stringreferenz `"100"` ist dort kein Treffer für die numerische Way-ID `100`, während die Relationsindexierung sie normalisiert. Direkte und normalisierte numerische Referenzen müssen übereinstimmen. Nicht-Way-Mitglieder und leere Referenzen werden wie bisher ignoriert.

Ein explizit übergebener Relationsindex bleibt Eingabekonfiguration; Rust wählt daraus selbst die beste Relation. Wiederholte Relationsobjekte pro Way bleiben erhalten und zählen wie in Python als zusätzliche Überdeckung. Ohne Index baut Rust die Zuordnung aus den ursprünglichen Mitgliedschaften selbst auf. Die Antwort verwendet Schema 1 mit `receiver` oder `null`. Ein zusätzliches `metadata_relation_id` im Kandidaten belegt die verwendete Metadatenrelation; der Adapter prüft die Zuordnung und entfernt nur dieses Nachweisfeld bei der Rekonstruktion des unveränderten Modells.

## Erhaltene Auswahlregeln

| Entscheidung | Regel |
| --- | --- |
| Relationsmetadaten eines Ways | Passende nicht leere Way-/Relations-Wikidata-ID, vorhandene Relations-Wikidata-ID, höchste Überdeckung im Index, vorhandener Relationsname, numerische Relations-ID |
| Mündungs-Way | Kein Haupt-Way; enthält die Mündung. Fließendes Gewässer muss nach dem ersten Mündungsvorkommen einen weiteren Knoten haben. Wasserflächen und Küstenlinien bleiben nicht gerichtete Kandidaten |
| Mündungsrangfolge | Gerichtete Fortsetzung nach der Mündung, vorhandener Name, numerische Way-ID |
| Mündungsfortsetzung | Empfangender Way beginnt am Mündungsknoten und ist dort der einzige externe fließende Way; zusätzliche Zuflüsse, Abflüsse oder `pressurised`-Verbindungen verhindern die Fortsetzungseinstufung |
| Relationskontakt an der Mündung | Erst wenn kein Way-Kandidat übrig bleibt: erste Wasserrelation in ursprünglicher Objektordnung mit direktem Way-Mitgliedskontakt. Keine neue Polygonprüfung, Rollenbedingung oder numerische Relationsrangfolge |
| Quellfortsetzung | Genau ein externer fließender Way am Quellknoten; mindestens zwei Knoten, endet an der Quelle und enthält sie genau einmal. Ein innerer Kontakt, umgekehrte Richtung, Wiederholung oder konkurrierender Anschluss genügt nicht |
| Druckleitung | `pressurised` zählt zur externen Anschlussmenge und darf Quellfortsetzung sein; sie wird nicht als normaler gerichteter Mündungs-Way behandelt |

Way-Namen und Way-Wasserart haben wie bisher Vorrang vor Relationswerten. Wikidata-ID und Fluss-ID bleiben getrennte Felder. Die unterschiedliche Behandlung leerer Wikidata-Werte bleibt erhalten: Das zweite leere Ergebnis einer Python-`or`-Verknüpfung kann als leerer String stehen bleiben, während die Relations-Fluss-ID anschließend auf `R<id>` zurückfällt. Ohne Relation bleiben die bisherigen Way-Werte beziehungsweise die übergebene Way-Fluss-ID-Zuordnung erhalten.

Die vorgelagerte [stehende Mündungsflächenwahl](terminal-waterbodies-migration.md) bleibt unabhängig auswählbar und hat weiterhin Vorrang. Bei einer ausgewählten Fläche wird der gerichtete Worker nicht aufgerufen. Der optionale native Pfad verändert weder den Hauptpfad noch die Anschlussgeometrie der Ausgabe.

## Orographische Uferseite

Rust berechnet die Uferseite aus dem ersten Mündungsvorkommen, dem unmittelbar folgenden Empfangsgewässerknoten und dem unveränderten ersten Hauptpfadknoten oberhalb der Mündung. Die lokale Längenskalierung bleibt `cos(radians(mouth.lat))`. Rechenreihenfolge und absolute Kreuzprodukttoleranz `1e-15` bleiben erhalten: darunter keine Uferseite, sonst positives Produkt `left`, negatives Produkt `right`. Fehlt ein benötigter Nachbarknoten oder der obere Hauptpfadknoten, bleibt die Seite leer. Es gibt keine Neuausrichtung des Empfangsgewässers, keinen nächsten räumlichen Treffer und keine GEOS-Projektion. Die lokale und CI-Abnahme erfolgen unter Linux; andere numerische Laufzeitumgebungen benötigen eine eigene Abnahme.

Die Python-Uferfunktion wird noch von nachgelagerten Terminalkontext-Überschreibungen verwendet. Innerhalb der hier abgegrenzten gerichteten Auswahl wird sie nicht aufgerufen.

## Nachweis und Fehlervertrag

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare --polygons-backend compare \
  --waterbodies-backend compare --sources-backend compare \
  --connections-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin nur mit Python aufgezeichnet werden. Lokale Abnahme am 12.10.2026: 2.425 Python-Tests einschließlich 242 neuer Tests, 21 Rust-Tests, rustfmt, Clippy mit Warnungen als Fehler und Wheel-Installation erfolgreich. 45 Anschlussfälle werden für beide Endpunkte in Rust und im Vergleichsmodus geprüft. 200 variierte Vektorkonfigurationen und Werte unmittelbar um die Toleranzgrenze bei acht Breitengraden prüfen die Uferseite. Gesperrte Python-Auswahl-, Relationswahl- und Uferfunktionen belegen die native Ausführung; vollständige Modelle werden auch mit gesperrten Python-Endpunkthelfern geprüft.

Vier tatsächlich kodierte PBFs prüfen eindeutige Fortsetzung, zusätzlichen Zufluss, umgekehrte Richtung und Druckleitung. Beide Gewässeransichten werden mit Python verglichen. Acht eingefrorene vollständige Modelle bleiben in jeweils drei Läufen mit allen bisherigen nativen und allen Vergleichsstufen unverändert. Der [Nachweisbericht](migration-proofs/endpoint-connections-reference-20261012.json) enthält Eingabe-/Quellhashes, Workerhash und Laufberichte. Die native CI prüft Python 3.10, 3.12 und 3.14.

Unbekannte Felder, Schemata oder Modi, leere Pfade, doppelte Objekt-/Index-/Fluss-ID-Einträge, nicht endliche Eingabekoordinaten, unbekannte Relationsindex-Referenzen und inkonsistente Mitgliedsreferenzen werden abgelehnt. Wiederholungen innerhalb einer Relationskandidatenliste bleiben zulässig. Der Adapter prüft exakte Antwortfelder, echte Integer-IDs, bekannte Objekte, Kontakt und Richtung, Metadatenherkunft, Relationszuordnung, Anschlussart und zulässige Uferwerte. Native Fehler oder Vergleichsabweichungen bleiben Fehler; Eingaben werden nicht verändert und es gibt keinen versteckten Backendwechsel.

## Verbleibende Grenzen

Der getrennte Workeraufruf überträgt weiterhin einen vollständigen Datensatz. Dies ist ein Paritätsnachweis, keine produktive Build-Integration oder Beschleunigungszusage; die spätere gemeinsame native Hydrologie soll diese Übergaben ersetzen.

Die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ist inzwischen separat nachgewiesen. Terminalkontext-Überschreibungen, geometrische Seitenbestimmung außerhalb dieser Ufergrenze, Nebenastzuordnung, `AreaIndex`, vorbereitete Durchflusskandidaten und finale Modellzusammensetzung bleiben Python. Als nächste fachliche Grenze folgt die Terminalkontext-Zuordnung von Quell- und Mündungsbeschreibungen. Die Python-Referenzen bleiben bis zu einer getrennt abgenommenen produktiven Integration erhalten.
