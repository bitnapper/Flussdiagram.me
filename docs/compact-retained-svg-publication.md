# Kompakte native SVG-Veröffentlichung

Schema 122 ergänzt `model_svg_file` für den normalen nativen Dateipfad. Der
vollständige Renderplan bleibt im Worker. Seine Geometrie, Fragmente,
Projektionswerte und Objektzuordnungen werden nicht mehr nach Python übertragen
und dort nicht in einen `SvgRenderPlan` rekonstruiert.

## Vertrag und Prüfgrenze

Der Request enthält wie bei Schema 121 Layout, Optionen, Stylesheet und die
bisherigen Ereignis-/Passagen-Identitätstokens. Modell und `y_queries` sind
weiterhin ausgeschlossen. Rust plant auf dem gehaltenen Modell, nach derselben
Altarmfilterung und nativen Abfrageableitung. Vor dem Schreiben werden
Planabmessungen, Sichtbarkeitsindizes, Projektionsabfragen und Passagenindizes,
Passagenidentitäten sowie deren erforderliche Abmessungen geprüft. Fehler
schreiben keine Datei und verändern keine gehaltenen Modelle.

Die Antwort enthält exakt `schema_version`, `key`, `river_id`, `output_path`,
`bytes`, `sha256` und `dimensions` mit `width` und `height`. Der Hash wird aus den
erzeugten UTF-8-SVG-Bytes ohne erneutes Einlesen der Datei berechnet. Der Store bindet die
Bestätigung an den angeforderten Modellschlüssel. Es gibt keine zusätzlichen
retained Handles und keine Änderung des Modells.

Python prüft Schema und Felder, Schlüssel, Gewässeridentität, den eigenen
Stagingpfad, die Größenbegrenzung, exakte Dateigröße, UTF-8, SHA-256 und
Abmessungen. Danach gelten dieselben SVG-Inhaltsprüfungen wie bisher:
XML-Deklaration und Abschluss, Wurzelattribute einschließlich ViewBox und
Renderoptionen, Titel, erlaubte Elemente und Attribute, endliche Koordinaten,
Geometriesyntax und Ebenenreihenfolge. Erst danach wird atomar veröffentlicht.
Beschädigte Bestätigungen oder Dateien lösen keinen Rückfall auf einen anderen
RPC aus; vorherige Zielausgaben bleiben erhalten.

Die detaillierte, modellabhängige Python-Prüfung des vollständigen Renderplans
wird unter Schema 122 nicht ausgeführt. Dies ist kein vollständiger Port aller
einzelnen Python-Planprüfungen: Die Prüfgrenze ist die erzeugte SVG-Datei; der
interne native Plan wird vor dem Schreiben auf die oben genannten Bindungen
geprüft. Der Compare-Modus bleibt auf Schema 121 und behält die ausführliche
unabhängige Planprüfung sowie den Vergleich mit dem Python-Renderer. Schema 96,
121 und die freien Modell-/Plan-APIs bleiben verfügbar.

## Umfang und verbleibende Arbeit

Die Dateibestätigungs- und SVG-Inhaltsprüfung benötigt nur Modellidentität und
Name. Die bisherige Python-Rekonstruktion bleibt aber für Metadaten,
Diagnoseprovenienz, Fortschrittsmeldungen, Identitätstokens und die vorgelagerte
Altarmfilterung erforderlich. `render_svg` wird weiterhin mit einem RiverModel
aufgerufen. Kompakte Quellrecords sowie GeoJSON-Prüfung bleiben ebenfalls
unverändert. Eine vollständige Entfernung des Python-Modells ist damit noch
nicht erreicht.

Die Abnahme vergleicht native SVG-Dateien mit dem ausführlichen Compare-Pfad
für alle drei Layouts und beide Skalen, Q-/R-/W-IDs, Altarmfilterung und
wiederholte Objektidentitäten. Die acht eingefrorenen OSM-Referenzfälle werden
zusätzlich mit dem unabhängigen Renderer verglichen. Fehlerprüfungen betreffen
Vertrag, Bindungen, Hashes und SVG-Inhalte; die nativen Vorprüfungen haben eigene
negative Unit-Tests. Ein separater Transportbeleg vergleicht Schema 121 und 122
auf den Referenzfällen. Daraus wird kein regionaler Laufzeit- oder RSS-Gewinn
abgeleitet.
