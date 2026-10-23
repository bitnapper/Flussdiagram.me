# Direkter Eingang für Quell- und Mündungsflächen

Die native Modellberechnung hat bisher bei jeder Quell-/Mündungsprüfung alle
Knoten, Ways und Relationen des Fluss-Teildatensatzes in `serde_json::Value`
überführt. Der interne Dispatcher hat diesen Baum unmittelbar wieder in den
typisierten Request der Gewässerflächenauswahl deserialisiert. Die Prüfung
erfolgt mindestens für Quelle und Mündung; die Terminalprüfung kann zusätzliche
Aufrufe auslösen.

Der gehaltene Modellpfad baut nun diesen typisierten Request direkt auf.
Die vorhandene Auswahlfunktion samt Validierung, Reihenfolge, Ringregeln,
Mitgliedsunterdrückung und Sortierung bleibt gemeinsam mit dem JSON-Protokoll
in Verwendung. Es werden weder Kandidaten vorab abgeschnitten noch Geometrien
oder OSM-Rollen umgedeutet. Der externe Schema-19-Aufruf bleibt unverändert.

Das entfernt die vollständigen temporären JSON-Bäume dieses Eingangs.
Typisierte Kopien der Koordinaten, Ways, Tags und Relationsmitglieder sowie
die Suchindizes der Auswahl bleiben bestehen. Andere JSON-Rundreisen der
Modellberechnung sind von dieser Änderung nicht betroffen.

Anlass ist ein serieller Q1644-Lauf auf dem DACH-Datensatz: vor dem Modell
rund 10,79 GiB RSS, bis zum Ende von `start` rund 16,60 GiB RSS und später
21,00 GiB Prozesshöchstwert. Diese Phasenmessung weist den Anteil einzelner
Unterfunktionen nicht aus. Die Änderung beseitigt einen nachgewiesenen
Kopierpfad, ist aber noch kein gemessener DACH-Speichergewinn und keine
vollständige Behebung der bisherigen Abbrüche.

Der neue Rust-Vergleichstest prüft den direkten Eingang gegen den bisherigen
JSON-Request für Quelle und Mündung, unterschiedliche Mitgliedsrollen,
fehlende Referenzen und fehlende Ways. Die vorhandenen Python-Referenztests
für Modellstart und Terminalflächen prüfen zusätzlich die fachlichen Ergebnisse.

Für einen Vorher-/Nachher-Vergleich Q1644 mit demselben PBF und einem Worker
in einen neuen Ausgabeordner berechnen. Ein bestehender Cache darf die
Modellberechnung nicht überspringen. Den bisherigen DACH-Ausgabestand erhalten.

## Punktobjekte in der Feature-Phase

Der nachfolgende Q1644-Lauf mit denselben DACH-Objektzahlen zeigte nach der
Terminaländerung 2,74 statt 7,04 Sekunden für `start` und rund 11,48 statt
16,60 GiB RSS am Phasenende. Der gesamte Prozesshöchstwert blieb mit
21,04 statt 21,00 GiB praktisch unverändert. In `features` stieg der RSS
anschließend von 11,48 auf 16,69 GiB. Das sind einzelne Phasenmessungen;
sie weisen keine Speicheranteile einzelner Unterfunktionen nach.

Der gehaltene Feature-Pfad erzeugt nun auch für die Netzpunktprojektion keine
vollständigen JSON-Kopien aller Knoten, Way-Knotenlisten und
Relationsmitgliedschaften mehr. Er erstellt direkt den typisierten Request
und verwendet dieselbe Schema-13-Projektionsfunktion samt Validierungen.
Nur die kleineren Modelloptionen, Regeln und Hauptlaufsegmente werden weiterhin
als JSON übergeben. Die früh erzeugte `plain_ways`-JSON-Liste entfällt ebenfalls.

Knoten und Tags, Way-Knotenlisten sowie Relationsmitgliedschaften werden
weiterhin typisiert kopiert. Es werden keine Kandidaten ausgefiltert.
Relationsreihenfolge, Behandlung fehlender Mitglieder, bereits zugeordneter
Punkte, Regelpriorität, Gleitkommaarithmetik und die Auswahl bei gleichen
Projektionsabständen bleiben unverändert. Externe JSON-Aufrufe verwenden
weiterhin denselben bisherigen Eingang.

Ein Rust-Vergleichstest prüft direkten und JSON-Eingang einschließlich
fehlender Mitglieder, mehrfacher Mitgliedschaften, unterschiedlicher
Relationsreihenfolge, bereits zugeordneter Punkte, leerer Segmente sowie
ungültiger IDs, Segmente und Regeln. Modell-Feature-, Netzwerkprojektions-
und vollständige Modelltests vergleichen zusätzlich mit der Python-Referenz.

Der Speichergewinn dieses zweiten Schritts ist noch nicht am DACH-Datensatz
gemessen. `transfers`, `branches`, Parallelitätswahl und Speicherfreigabe
zwischen Modellen sind nicht Teil dieser Änderung.
