# Native SVG-Abfragen aus dem gehaltenen Modell

Schema 121 ergänzt `model_svg_file`. Rust leitet die für das vollständige SVG
benötigten Kilometerabfragen aus seinem gehaltenen Modell ab. Python sendet
Layout, Optionen, Stylesheet und die bisherigen Objektidentitätstokens, aber
keine `y_queries` und kein Modell. Schema 96 bleibt mit expliziten Abfragen
verfügbar; äußere und innere Schema-Version müssen übereinstimmen.

Die Ableitung erfolgt nach dem bisherigen Ausschluss von Altarmen und vor der
Umwandlung von IDs in Dezimalstrings. Sie berücksichtigt alle Float-Werte sowie
Zahlen in Feldern mit `km` oder `sections`, einschließlich verschachtelter
Seitennetze. Hinzu kommen null und die Hauptlauflänge. Die Werte werden endlich,
sortiert und eindeutig gehalten. Von den Metadaten werden ausschließlich
`underground_main_sections` berücksichtigt. Fremde Metadaten werden nicht zu
Layoutabfragen. Explizite `y_queries` sind unter Schema 121 ein Vertragsfehler.

Python prüft die zurückgegebenen Abfragen weiterhin unabhängig anhand seiner
Referenzsicht. Dieser Feldzugriff erstellt keine rekursive `asdict`-Kopie des
vollständigen Modells mehr. Die bestehenden Prüfungen für Plan, SVG-XML,
Identität, Koordinaten, Dateigröße und atomare Veröffentlichung bleiben erhalten;
der Compare-Pfad vergleicht weiterhin mit dem unabhängigen Python-Renderer.
Es werden keine zusätzlichen Worker-Handles angelegt und keine gehaltenen
Modelle verändert.

Dies ist ein vorbereitender Abbau der Python-Modellabhängigkeiten: Das Modell
wird weiterhin über Schema 87 übertragen und in Python rekonstruiert. Metadaten,
Diagnoseprovenienz, Fortschrittsmeldungen, SVG-Planvalidierung und
Objektidentitätstokens verwenden es weiterhin. Auch kompakte Quellrecords und die
GeoJSON-Inhaltsprüfung bleiben erforderlich. Eine vollständige Entfernung der
Rekonstruktion ist mit diesem Schritt nicht erreicht.

Die funktionelle Abnahme deckt alle drei SVG-Layouts, beide Skalen, Q-/R-/W-IDs,
Altarmfilterung, wiederholte Objektidentitäten, native Batch-Referenzfälle,
Standalone-SVGs und Fehlerbereinigung ab. Zusätzlich werden Schema 96 und 121
direkt auf gleiche Pläne und gleiche SVG-Bytes geprüft. Reale regionale
Laufzeit- oder RSS-Gewinne werden aus diesen Vertragsprüfungen nicht abgeleitet.

Prüfstand vom 20. Oktober 2026: 134 gezielte Python-Tests und die vollständige
Suite mit 12.131 Tests bestanden (316,85 s), jeweils mit aktiviertem Rust-Worker
und für die Gesamtsuite verfügbarem osmium. Außerdem bestanden 79 Rust-Tests,
`cargo fmt --check`, Clippy für alle Targets mit `-D warnings` und der
Wheel-Smoke-Test außerhalb des Quellverzeichnisses. Quell- und Binärhashes sowie
die Prüfkommandos stehen im [maschinenlesbaren Beleg](migration-proofs/retained-native-svg-queries-20261020.json).
