# River-JSON direkt aus gehaltenen Batch-Modellen

Schema 97 (`model_json_file`) schreibt `river.json` aus dem fertigen Modell im
Rust-Worker. Python überträgt Modellschlüssel, Flusskennung, temporären Pfad und
die aktuellen Publikationsmetadaten als geordneten JSON-Text. Die vollständigen
Modellfelder werden für diesen Export nicht erneut an Rust gesendet. Die
Metadaten enthalten weiterhin die nach der Modellbildung ergänzten OSM-Objekte
und QA-Ergebnisse; auch die nativen Metadaten sind darin enthalten.

Rust prüft Schlüsselbesitz und Q-/R-/W-Kennung über dieselbe Publikationsgrenze
wie SVG und GeoJSON. Der Schreiber verwendet die Feldreihenfolge und optionalen
Standardwerte der Python-Dataclasses einschließlich verschachtelter Ereignisse,
Verzweigungen, Passagen, Empfänger und Quellen. Die bekannten Präfixreihenfolgen
von Verzweigungs-Dictionaries werden wiederhergestellt. Für R-/W-Identitäten
bleibt `wikidata_id` null und `river_id` steht am Ende. Geordneter Metadaten-Text
bewahrt Unicode, große Ganzzahlen, doppelte nach String konvertierte Schlüssel
und die Python-Zahlenschreibweise. Das setzt ein fertiggestelltes natives Modell
voraus; der allgemeine freie JSON-Schreiber bleibt Schema 84.

Der Worker antwortet mit Schema, Flusskennung, Pfad und Bytezahl. Python prüft
die exakte Bestätigungsform, positive Bytezahl, Dateilimit, tatsächliche Länge,
lesbares JSON-Objekt und öffentliche Identität. Compare vergleicht zusätzlich
alle Bytes gegen `model.as_dict()`. Erst danach wird die Datei atomar
veröffentlicht. Fehler erhalten eine vorhandene Zieldatei und entfernen Staging.
Ein Dateilimitfehler nach erfolgreicher Antwort lässt die Session benutzbar.
Modellhandles und logische Budgetbuchung bleiben unverändert.

Der native Website-Batch verwendet den gehaltenen Export automatisch. Ohne
Modellschlüssel bleibt der freie Export verfügbar; ein gehaltener Schlüssel
benötigt die besitzende Worker-Session. Andere Ausgabeadapter lesen weiterhin
das vollständige Modell über Schema 87. Python serialisiert weiterhin die
Metadaten; vollständig native Publikation bleibt offen. Der vollständige Graph
bleibt bis zum Drop gehalten. Ein neu gebauter Worker mit Schema 97 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
