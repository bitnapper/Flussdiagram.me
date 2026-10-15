# Gerichtete Quell-/Mündungsverbindungen im gehaltenen Modell

`dataset_model_connections(dataset_key, model_key, save_as=..., way_river_ids=...)`
verknüpft einen gehaltenen Modellanfang beziehungsweise seine Passage-/Ereignis-
fortsetzung mit gerichteten Endpunktverbindungen. Rust setzt die bestehende
Priorität stehender Mündungsgewässer, gerichteter Unterläufe und nicht gerichteter
Wasserflächen/Küsten um. Bewiesene Elternkontexte überschreiben den Empfänger und
liefern die bereits vorhandene Herkunfts-/Uferzuweisung.

Die Felder `mouth_receiver`, `terminal_source_donor` und
`source_continuation_candidate` lassen sich separat abfragen. Die Fortsetzung
liefert ausschließlich ein Handle. Der Quellfortsetzungskandidat ist bewusst
noch keine endgültige Quelle: Quellbildung aus Zweigen und Umleitungsgeber müssen
zuvor ausgewertet werden. `way_river_ids` dient wie bisher der regionalen
Identitätszuweisung; es enthält keine vorbereiteten Verbindungsentscheidungen.

Die Fachpakete entstehen im Rust-Prozess direkt aus dem importierten Datensatz.
Python-Endpunkt-/Terminaladapter und deren Referenzalgorithmen werden dabei nicht
aufgerufen. Ein gemeinsamer Fortsetzungshelfer prüft für alle weiteren Stufen
Datensatzschlüssel und Importrevision. Andere/ersetzte Importe und ungültige
Zustände werden abgelehnt; erfolglose Schritte erhalten vorhandene Handles.

## Prüfung

57 neue PBF-Kompositionsfälle bestehen: sechs vollständige Referenzfälle nach
Passage-/Ereigniskomposition, 39 Endpunktszenarien zu Richtung, Konkurrenz,
Relationsrangfolge, Namen/Identitäten, Uferseite, Küsten/Wasserflächen und großen
IDs, sechs Eltern-/Gewässerprioritätsfälle und sechs Zustands-/Fehlerfälle.
Alle Empfängerfelder stimmen exakt mit der Python-Referenz überein. Auch
wiederholte Fortsetzung und unveränderte Ausgangszustände sind geprüft.

179 gezielte Modell-/Verbindungs-/Workerfälle, 33 Rust-Tests, Clippy sowie
Debug- und Release-Build bestehen. Für den inzwischen größeren
Worker gilt die bestehende Release-Einstellung `codegen-units=1` nun auch für
Debug- und Testprofile: Rust 1.99 erzeugte sonst erneut unaufgelöste versteckte
Symbole beim Linken. Alle **8.933 Tests** bestehen mit frischem Release-Worker und osmium. Auch
rustfmt und der separat installierte Wheel-Smoketest aus einem isolierten
Checkout bestehen. Nachweis:
migration-proofs/native-model-connections-reference-20261015.json.

Python bleibt Standard. Die zusätzlichen Modellaufrufe ersetzen den normalen
Python-Gesamttreiber noch nicht. Interne JSON-Pakete und Kopien bestehen weiter;
keine Leistungszusage oder harte RSS-Grenze. Seitenläufe/Transfers,
Quellbildungs-/Spenderentscheidungen und abschließende Modellkomposition fehlen.
