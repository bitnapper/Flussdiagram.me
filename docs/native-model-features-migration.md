# Native Passagen- und Ereigniskomposition

`dataset_model_features(dataset_key, model_key, save_as=...)` setzt den gehaltenen
nativen Modellanfang fort. Rust übernimmt die vollständige Komposition von
Knoten-/Polygonpassagen, Quellgewässer-Ausschluss und stabiler Passagensortierung,
Netzwerk-Punktprojektion samt Segmentaudit, Way-/Relationsbauwerken, Brücken und
Aquädukten sowie Dammkorrekturen an Passagegrenzen. Die bisherigen Python-
Paketierungs- und Geometrieadapter werden dafür nicht aufgerufen.

Die Konfiguration enthält ausschließlich GEOS-Runtime und die bisherigen
geordneten Feature-/Strukturregeln. Die Geodäsie-Runtime des Modellanfangs bleibt
im Zustand erhalten. Der Aufruf liefert nur ein neues Handle. Gezielt lesbare
Bestandteile sind `passages`, `projected_events` und `network_projection_audit`;
Graph und vorhandene Modellbestandteile bleiben intern erhalten.

## Datensatzbindung und Fehler

Jeder erfolgreiche Import erhält eine neue, im Prozess monoton steigende
Revision. Ein Modellanfang hält Datensatzschlüssel und Revision fest. Die
Fortsetzung lehnt einen anderen oder inzwischen ersetzten Datensatz ab; auch
Löschen und anschließender Neuimport unter demselben Schlüssel legitimieren
keinen alten Modellzustand. Ein neuer Modellanfang ist danach erforderlich.

Die bestehende Atomizität der Handleübernahme gilt: Ein fehlerhafter Schritt
veröffentlicht keinen neuen Zustand. Die ursprüngliche Modellstufe bleibt
abfragbar. Wiederholte Fortsetzung aus demselben Zustand ist deterministisch.
Timeout und Prozessgruppenabbruch sowie Halte-/Framegrenzen bleiben erhalten.

## Nachweis und Grenzen

50 neue Fälle prüfen die Komposition mit echten Fixture-PBFs: sechs bestehende
Referenzen, 25 Polygonvarianten einschließlich Löchern/geteilten Ringen,
fehlender/ungültiger Geometrie und großer IDs, fünf Kreuzungs-, sechs Bauwerks-
und vier Projektionsfälle sowie vier Datensatz-/Zustandsfehler. Der große ID-Fall
verwendet eine ID oberhalb 2^53; die künstliche 2^60-Way-ID wird von osmium wegen
seiner Index-Speichergrenze abgelehnt. Die nativen i64-Grenzen sind separat im
Hauptpfad-Schritt geprüft. Native Ergebnisse stimmen in Kilometern, Sortierung,
Ereignisfeldern und Segmentaudit exakt mit Python überein. Python-Fachadapter
sind während der nativen Aufrufe blockiert.

Alle **8.876 Tests** bestehen mit frischem Release-Worker und osmium.
Zusätzlich bestehen 122 gezielte Modell-/Transportfälle, 33 Rust-Tests, rustfmt,
Clippy und der separat installierte Wheel-Smoketest aus einem isolierten Checkout.
Nachweis: migration-proofs/native-model-features-reference-20261015.json.

Interne Paketgrenzen verwenden weiterhin JSON-Werte und Kopien. Die Laufzeit
übergibt vollständige Datensätze/Graphen dabei nicht an Python zurück. Es gibt
keine Leistungszusage oder harte RSS-Grenze. Seitenläufe/Transfers, vollständige
Quell-/Mündungsverbindungen, Modellfinalisierung und Einbindung in den normalen
Gesamttreiber bleiben weitere Arbeit.
