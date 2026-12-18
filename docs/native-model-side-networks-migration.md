# Seitennetze aus gehaltenem Modellzustand

`dataset_model_side_networks(dataset_key, model_key, save_as=...)` setzt die
gehaltene Transferkomposition mit dem vollständigen bisherigen
`find_side_networks`-Abschnitt fort. Der Aufruf liefert nur ein Handle.
`side_network_branches`, `side_stream_way_ids` und
`unresolved_side_stream_components` lassen sich getrennt über JSON-Pointer
lesen. Für die Prüfung bleibt auch `side_network_graph` mit geordneten Kanten
und Vorwärts-/Rückwärtsnachbarschaften im Worker gehalten.

Rust baut den gerichteten Nicht-Hauptlaufgraphen aus dem importierten Datensatz
und dem vorhandenen Hauptgraphen. Bewiesene Eltern-Ways und bereits verbrauchte
Transfer-Ways bleiben ausgeschlossen. Darauf folgen Kanalorientierung,
begrenzte Rücklaufpfadsuche, überlappende Pfadgruppen, Relations-/Namensauswahl,
Publikationsveto, alternative Routen und vollständige Seitennetz-Zweige. Python
übergibt ausschließlich Handles und den bisherigen Ordnungs-/Summationsvertrag.
Die importierten Daten und vorbereiteten Graphen werden nicht an Python
zurückgegeben.

Die Rücklaufpfadsuche endet an belegten gemeinsamen Knoten mit dem
Mündungsgewässer. Ein anderer Ast derselben Ausleitung kann zum Hauptlauf
zurückkehren. Die gerichtete Erreichbarkeit filtert Anschlusskombinationen,
bevor die Kürzestwegsuche startet. Für Alternativen zählen nur Verzweigungen
und Zusammenläufe gegen das Limit von 80 Knoten. Die Pfade behalten sämtliche
Geometrieknoten. Bis zu 16 zusätzliche Pfade werden dargestellt.

Die Korrektur rückwärts erfasster zurückkehrender Kanäle komponiert native
Identitätsauswahl, Hauptkomponente, Endpunktprüfung, erzwungene Pfade,
Elternnachweis und den Vorrang stehender Endpunktgewässer. Der Elternnachweis
wird mit dem vorhandenen Modellstart geteilt. Gerichtete Graphänderungen erhalten
Knoten-, Nachfolger- und Vorgängerreihenfolge sowie die Way-Anteile gemeinsam
benutzter Kanten. Das Entfernen einer Kante verschiebt nicht sämtliche
Kantenindizes; die sichtbare Reihenfolge wird separat aus den Nachbarschaften
gelesen. Ein gemeinsamer Kantenindex vermeidet wiederholte lineare
Provenienzsuchen im Gesamtgraphen.

Die Montage verwendet die vorhandenen geprüften nativen Fachkerne. Set-Historie
und Pfadpositionen erhalten die bisherigen Entscheidungen bei gleichen Längen,
mehreren Anschlüssen, Relationsrangfolgen und Gruppenzusammenführungen.
Unveröffentlichte anonyme Netze verbrauchen weiterhin ihre Ways. Grenz- und
Zyklusdiagnosen sowie umgekehrte Kanal-Ways bleiben in bisheriger Reihenfolge.
Noch nicht gesetzte optionale RiverBranch-Felder verwenden wie beim nativen
Transferkernel die bisherigen Modellvorgaben beim Dekodieren.

84 neue PBF-Kompositionsfälle vergleichen sämtliche Zweigfelder, verbrauchte
Ways, Diagnosen und den gerichteten Graphen mit Python. Die Referenz wird vor
der nativen Komposition berechnet; währenddessen sind Python-Seitennetz- und
Elternnachweisalgorithmen gesperrt. Die Fälle enthalten sechs Referenz-PBFs nach
Features/Endpunkten, 18 Kanalvarianten, die Elternansicht, Pfad-/Größengrenzen,
anonyme und benannte Netze, Fischpässe, große IDs, gleiche Alternativlängen,
mehrere korrigierte Kanäle, 20 Zufallsgraphen und Fehlergrenzen. Wiederholung,
unveränderte Eingabehandles und veraltete Importrevisionen sind ebenfalls geprüft.

Dies ist noch kein vollständiger nativer Modelltreiber. Die Zusammenführung von
Seitennetzen und Transfers, direkte Hauptlaufzweige, Untergrund-/Merkmalsmontage,
Quellbildung und Spenderentscheidungen sowie die abschließende Modell- und
Regional-/CLI-Komposition bleiben weitere Stufen. Python bleibt Standard; der
normale Gesamttreiber verwendet seine bisherigen Adapter. Interne JSON-Pakete
und Kopien bestehen weiter. Kein Versprechen einer Beschleunigung, harten
RSS-Grenze oder bereits erfolgten Abnahme mit großen realen PBFs.

## Prüfstand

9.079 vollständige Python-/Integrationstests mit Debug-Worker und osmium;
493 gezielte Kompositions-/Modell-/Hauptpfad-/Worker-/Transferfälle mit frischem
Release-Worker; 35 Rust-Tests, rustfmt, Clippy mit `-D warnings` für alle Targets
und der separat installierte Wheel-Smoketest bestehen. Der Nachweis steht unter
`migration-proofs/native-model-side-networks-reference-20261016.json`.

GitHub-CI scheitert erneut vor Runnerzuweisung: alle fünf Jobs haben
`runner_id=0` und keine ausgeführten Schritte. Die Ursache ist aus den Jobdaten
nicht bestimmbar. Lokale Prüfungen ersetzen keine erfolgreiche GitHub-CI.
