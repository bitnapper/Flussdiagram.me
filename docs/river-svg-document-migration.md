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

Die Anfrage enthält `plan_request` gemäß Renderplanprotokoll 73, `waterway_link_mode`, `component`, `stylesheet` und `stylesheet_reference`. Der freie Dateiaufruf verwendet Schema 95 und `component=document`: Rust schreibt die temporäre Datei und antwortet mit Plan, Flusskennung, Pfad und Bytezahl. Schema 94 mit `plan` und `svg` bleibt für direkte In-Memory-Aufrufe verfügbar. Direkte Schema-1-Aufrufe bleiben verfügbar, einschließlich der Komponenten `branches` und `terminals`; die Schema-1-Dokumentantwort enthält ausschließlich `schema_version=1` und `svg`.

Der Adapter prüft die Antwortform, XML, Dokumentidentität, Optionen, Dimensionen, Titel und Ebenenreihenfolge, erlaubte Elemente, fehlende Eventhandler sowie endliche Zahlen und Pfad-/Transformationsgrammatik. Der Dateipfad liest das temporäre SVG begrenzt ein und veröffentlicht es erst nach Validierung und gegebenenfalls vollständigem Compare atomar. Details: [native-svg-file-ack.md](native-svg-file-ack.md).

## Grenzen

Der produktive Rust-/Compare-Pfad verwendet inzwischen Schema 95: Plan und vollständiges Dokument entstehen in einem Aufruf mit einmaliger Planung. Beide Prüfgrenzen bleiben erhalten; Schema 1 bleibt für direkte Aufrufe verfügbar. Details und Abnahme: [native-svg-single-plan.md](native-svg-single-plan.md). Vollständig native Orchestrierung und weiterer Abbau der JSON-/Prozessgrenzen bleiben offen. Stylesheet-Dateien und Kommandozeilenoptionen werden weiterhin vom aufrufenden Python-Code eingelesen.

Die Referenztests prüfen alle drei Layouts, uniform/proportional, Debugzustände, Linkmodi, externe Stylesheets, eingebettete und alleinstehende SVGs, verschachtelte Passagen, Nebenlauf-Details, Quellen und Mündungen. Der zusätzliche Komponentenvergleich umfasst 768 Nebenarm-Ausgaben; der vollständige Vergleich umfasst 2.208 Dokumente. Abschließende Testzahlen, Quell- und Workerhashes stehen im Nachweis unter `migration-proofs/river-document-reference-20261015.json`.

Native Batches können Modell und SVG-Ausgabe inzwischen mit Schema 96 im Worker verbinden. Plan-/Dateiprüfung und atomare Veröffentlichung bleiben erhalten: [native-retained-model-svg.md](native-retained-model-svg.md).
