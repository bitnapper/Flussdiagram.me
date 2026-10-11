# Katalog als nächste Migrationsgrenze

Stand: 11. Oktober 2026. Python bleibt Standard und Referenz; dieser Schritt enthält noch keinen Rust-Worker.

## Messbefund und erste Änderung

Die reale DACH-Messung mit Elbe, Oker und Mühlengraben verwendet einen unveränderten PBF mit SHA256 `4d77dfffe3aa8a11663e854516d4e98331c864f06ee48e58f0444652752623d0`. Drei erfolgreiche Läufe ergeben 750,34 Sekunden Gesamtmedian, davon 133,58 Sekunden für den Aufbau und die Ausgabe des Katalogs in der Abschlussphase. Alle Läufe enthalten 122.468 Kataloggewässer. Diagramme werden nur für die drei ausgewählten Gewässer erzeugt; der räumliche Katalog umfasst weiterhin den gesamten Extrakt.

`catalogue_geometry_seconds` misst `write_catalogue` insgesamt: Gruppierung und Identitäten, Koordinatenaufbereitung, Bounding Boxes, optionalen Gebietsfilter sowie JSON-Encoding und Schreiben. Es ist keine isolierte Messung geometrischer Berechnungen. Der PBF-Import bleibt mit 309,68 Sekunden der größte einzelne Gesamtschritt.

Der Regional-Build erzeugte den vollständigen Katalog zweimal: vor der Gewässerauswahl und erneut vor der Veröffentlichung. Die zweite Konstruktion entfällt jetzt. `catalogue_for_publication` übernimmt den unbeschnittenen Quellkatalog aus denselben unveränderten OSM-Daten, ergänzt `diagram_available` und wendet den Gebietsfilter an. Features, Metadaten und Bounding Boxes werden für die Veröffentlichung getrennt gehalten; Koordinaten bleiben gemeinsam genutzte, unveränderliche Daten. Die Veröffentlichung stehender Gewässer darf ihre Features ergänzen und Verfügbarkeiten ändern, ohne den Quellkatalog zu verändern.

Der eigenständige Katalog-CLI und `write_catalogue` ohne Quellkatalog behalten den bisherigen Aufbauweg. Das ist noch keine Backendauswahl und kein Rust-Fallback. Es gibt keine neue Konfiguration oder Pflichtabhängigkeit. Die reale Zeitersparnis ist noch nicht gemessen; insbesondere sind die gesamten 133,58 Sekunden nicht vermeidbare Doppelarbeit.

## Eingabe- und Ausgabevertrag

Die bestehende Kataloggrenze ist `build_catalogue(OsmDataset, diagram_wikidata_ids, region_bbox)`. Für einen Rust-Prototyp darf daraus eine kleinere, gemessene Teilfunktion ausgewählt werden; die vollständige Hydrologie gehört nicht dazu.

| Eigenschaft | Zu bewahrende Bedeutung |
|---|---|
| Identitäten | Q-, R- und W-IDs und vollständige ganzzahlige OSM-IDs; keine Umbenennung |
| Auswahl | Relationsrollen und verschachtelte Mitglieder wie in Python; `tributary` bleibt aus Relationsgeometrien ausgeschlossen |
| Reihenfolge | Features nach Gruppen-ID, Ways nach OSM-ID, Knoten in Way-Reihenfolge; Segmentreihenfolge erhalten |
| Fehlende Daten | Fehlende Knoten trennen Segmente; keine Verbindung über Lücken; Segmente mit weniger als zwei Koordinaten entfallen |
| Koordinaten | Unveränderte WGS84-lon/lat-Werte; keine Rundung, Vereinfachung oder automatische Korrektur |
| Geometrie | Keine Segmente → `null`, eines → `LineString`, mehrere → `MultiLineString`; Bounding Box aus ausgegebenen Koordinaten |
| Vollständigkeit | Fehlende Ways, Knoten und Unterrelationen bestimmen `geometry_complete` wie bisher |
| Gebiet | Tatsächlicher Linienkontakt mit der geschlossenen Bounding Box; nicht nur überlappende Feature-Bounding-Boxes |
| Veröffentlichung | Ohne Auswahl kein `diagram_available`; sonst explizites Boolean anhand der Q-/R-/W-Identität |

`tests/fixtures/catalogue_reference.json` friert zwölf Python-Ausgaben aus fünf vorhandenen Offline-Fixtures ein, einschließlich Auswahl ohne Diagrammfilter, expliziter Verfügbarkeit und Gebietsfiltern. Die Ursprungsdateien tragen SHA256-Prüfsummen. Quellstand: `b6ab4fa6e77bd59ae67bf533c31ec30eb3459fb1`. Die Tests vergleichen den bisherigen und den wiederverwendenden Python-Pfad mit diesen Referenzen sowie die geschriebenen GeoJSON-Bytes miteinander. Änderungen der Referenz sind gesondert fachlich zu prüfen. Die kleinen Fixtures belegen keine reale DACH-Leistung.

## Nächster Rust-Schritt

Zuerst die Laufzeit der entfallenen Doppelarbeit mit dem bisherigen Benchmark vergleichen. Den verbleibenden Anteil in Koordinatenaufbereitung und Serialisierung unterscheiden, bevor eine Rust-Grenze festgelegt wird. Mögliche kleine Grenzen sind die Segment-/Bounding-Box-Erzeugung oder die GeoJSON-Ausgabe; Relationsauflösung und Identitätsbildung können zunächst Python bleiben. Es wird nicht vorsorglich beides implementiert.

Ein erster optionaler Rust-Vergleich muss die Referenzen erhalten und Transport, Prozessstart, Schreiben und Speicherbedarf vollständig mitmessen. Python bleibt bis zur Abnahme Standard; bei fehlendem Rust bleibt der reine Python-Installationsweg nutzbar. Die Fallback- und Freigaberegeln im [Migrationsplan](rust-migration.md) gelten unverändert. Erst ein echter Vergleich rechtfertigt die produktive Umschaltung.
