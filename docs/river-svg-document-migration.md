# Vollständiger nativer Fluss-SVG-Schreiber

`--river-svg-document` erzeugt die vollständige Fluss-SVG in Rust aus neutralem Modell, Renderoptionen und Stylesheet-Inhalt oder -Referenz. `--svg-backend rust` verwendet diesen Schreiber nach der bisherigen strikten Planvalidierung. `compare` prüft sowohl den Renderplan als auch das vollständige Dokument bytegenau und veröffentlicht die Python-Referenz. Der Standard bleibt Python.

## Neu abgeschlossene Komponenten

- Compact/wide- und Metro-Nebenarmcontainer, Beschriftungen und Interaktionsflächen.
- Innere Nebenlauf-Ereigniscontainer, Titel-/Namensregeln, Beschriftungen und Interaktionen.
- Untergeordnete Zuflusscontainer und Labels einschließlich endgültiger Metro-Koordinaten.
- Quellgewässer, Quellfortsetzungen, Quellzusammenflüsse, Mündungsgewässer und Ko-Zuflüsse samt Labels, Barrierefreiheit und Treffflächen.
- Wasserweg-Verknüpfungen für none, direct, host und standalone einschließlich bestehender Q-/R-/W-Identitäten.
- Debugkarten für Arme, Ereignisse und Passagen einschließlich OSM-Links, QA-Hinweisen, Match- und Quell-/Mündungsinformationen.
- Dokumentkopf, Style-Einbindung oder Stylesheet-Referenz, Titel, Hintergrund, Ebenenreihenfolge und Abschluss.

Bestehende native Geometrie-, Symbol-, Passage-, Hauptlauf-Ereignis- und Legendenfragmente werden wiederverwendet. Python liefert keine vorbereiteten Labels, Linkfragmente, Debugkarten oder Dokumentteile. Gegen gesperrte Python-Renderplan-/Serializer-/Link-/Debugkartenhelfer bleibt die native Gesamtausgabe funktionsfähig.

## Protokoll und Fehlerverhalten

Die Anfrage hat Schema 1 und enthält `plan_request` gemäß Renderplanprotokoll 73, `waterway_link_mode`, `component`, `stylesheet` und `stylesheet_reference`. Produktionsaufrufe verwenden `component=document`; Komponentenprüfungen können `branches` oder `terminals` anfordern. Die Dokumentantwort enthält ausschließlich `schema_version=1` und `svg`.

Der Adapter prüft die Antwortform, XML, Dokumentidentität, Optionen, Dimensionen, Titel und Ebenenreihenfolge, erlaubte Elemente, fehlende Eventhandler sowie endliche Zahlen und Pfad-/Transformationsgrammatik. Erst nach Validierung und gegebenenfalls vollständigem Compare wird die Datei geschrieben. Die vorhandene Schreibsemantik bleibt erhalten; diese Stufe führt keine neue atomare Gesamtveröffentlichung ein.

## Grenzen

Die Python-Orchestrierung ruft zunächst die bereits abgesicherte native Plan-Grenze und danach den vollständigen nativen Dokumentschreiber auf; dieser berechnet seinen Plan selbst erneut. Die doppelte Planung wird ausdrücklich nicht als Leistungsverbesserung dargestellt. Persistente native Orchestrierung und der Abbau unnötiger JSON-/Prozessgrenzen sind die folgenden Arbeiten. Stylesheet-Dateien und Kommandozeilenoptionen werden weiterhin vom aufrufenden Python-Code eingelesen.

Die Referenztests prüfen alle drei Layouts, uniform/proportional, Debugzustände, Linkmodi, externe Stylesheets, eingebettete und alleinstehende SVGs, verschachtelte Passagen, Nebenlauf-Details, Quellen und Mündungen. Der zusätzliche Komponentenvergleich umfasst 768 Nebenarm-Ausgaben; der vollständige Vergleich umfasst 2.208 Dokumente. Abschließende Testzahlen, Quell- und Workerhashes stehen im Nachweis unter `migration-proofs/river-document-reference-20261015.json`.
