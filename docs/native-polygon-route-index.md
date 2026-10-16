# Wiederverwendete Polygonpfade und räumliche Kandidaten

Die gehaltene Polygonkomposition bereitet Pfadpositionen, Pfadkoordinaten und
GEOS-Kontext einmal pro Haupt- oder Seitenpfad vor. Zuvor wurden sie für jede
einzelne Wasserfläche erneut aufgebaut. Die Koordinaten und Mitglieds-Ways
des Zielpolygons bleiben auf dessen Geometrie begrenzt.

Ein sortierter Hüllenindex filtert Pfadsegmente nach Polygonhülle; ein nach
Längengrad sortierter Knotenindex begrenzt die Punkttests. Die Filter sind
konservativ und schließen Hüllengrenzen ein. Fehlende Koordinaten werden wie
zuvor übersprungen. Kandidaten werden vor der GEOS-Verarbeitung nach ihrem
ursprünglichen Pfadindex sortiert: wiederholte Knoten und Gleichstände bei
Extremwerten behalten ihre bisherige Reihenfolge. Die exakte GEOS-Prüfung,
Ring-/Lochmontage, Schnittoperation und Kilometrierungsformel bleiben erhalten.

Der Segmentindex ist ein sortierter Hüllenindex, kein vollständiger R-Baum:
im ungünstigsten Fall wird weiterhin ein linearer Präfix geprüft. Er hält
keine GEOS-Geometrien über fremde Kontextlebenszeiten hinweg. Standalone-
Anfragen bleiben vollständig validiert und verwenden denselben Projektionscode.

Quellstand: `4f6f7010dda9c4f209de5e00fdbf601d80d57cff`,
Tree: `e414a5b92b905ea38660536d70c10f61f81c6b2c`.
590 gezielte Release-Tests für Geometrie, Merkmale, Zweige, vollständige
Modelle und CLI-/Regionalintegration bestehen (70,51 s). Dazu gehören
Randberührungen, Löcher, geteilte Ringe, fehlende Mitglieder, wiederholte und
umgekehrte Pfade sowie 100 variierte Polygonlayouts. 35 Rust-Tests, rustfmt
und Clippy für alle Targets mit `-D warnings` bestehen ebenfalls. Die gesamte
Python-Suite wurde für diese drei nativen Quelldateien nicht erneut ausgeführt.

Die GitHub-CI des Implementierungsstands endet vor Runnerzuweisung: Run
38888016834 hat bei allen fünf Jobs `runner_id=0` und keine ausgeführten
Schritte. Die Ursache ist damit nicht bestimmbar; der PR bleibt Draft.
## Direkter Elbe-Modellvergleich

Derselbe gespeicherte Niedersachsen-Elbe-Datensatz wurde mit bisherigem und
neuem Release-Worker abwechselnd geprüft, ohne parallele Builds/Tests. Alle
vier Modelle stimmen in sämtlichen Feldern mit Python überein.

| Version | Erster Lauf | Zweiter Lauf | Merkmalsstufe |
| --- | ---: | ---: | ---: |
| Bisheriger Worker | 34,74 s | 32,62 s | 22,47 / 21,12 s |
| Neuer Worker | 15,98 s | 14,49 s | 4,02 / 3,51 s |

Python benötigt im selben Prozess einmal 5,26 s für Graph und Modell. Es sind
zwei native Messpunkte je Version und ein Python-Messpunkt, keine breite
statistische Leistungsabnahme. Für diesen isolierten Vergleich wurde keine
eigene RSS-Messung vorgenommen. Native bleibt langsamer als Python.
## Vollständiger PBF-Build mit drei ausgewählten Diagrammen

Die identische Geofabrik-PBF `niedersachsen-261015.osm.pbf` wurde vollständig
importiert; SHA-256 wurde anschließend erneut geprüft. Ein Worker, Metro-Layout,
Elbe Q1644, Oker Q701512 und Mühlengraben Q89992007, drei neu gebaute
Diagramme, keine Wiederverwendung und keine Fehler, 12.089 Kataloggewässer.
Alle neun Diagrammdateien (JSON/SVG/GeoJSON), Manifest, Gesamtkatalog und
Web-Index sind bytegleich mit dem bisherigen Python-Build.

| Einzellauf | CLI-Gesamtzeit | PBF-Laden | Abgetastete Prozessbaum-RSS |
| --- | ---: | ---: | ---: |
| Python-Baseline | 114,58 s | 57,70 s | 4,19 GiB |
| Native vor Pfadwiederverwendung | 195,06 s | 76,89 s | 5,29 GiB |
| Native mit Pfadwiederverwendung | 145,11 s | 62,06 s | 5,29 GiB |

Die Elbe-Merkmalsstufe sinkt im Regional-Lauf von 21,84 auf 3,56 s,
die Oker-Merkmalsstufe von 7,85 auf 1,23 s. Die gesamten Flusszeiten betragen
24,70 / 15,23 / 0,34 s (Elbe/Oker/Mühlengraben) statt 45,66 / 24,23 / 0,38 s.
Die frühere Messung und die neue haben unterschiedliche Cache-/Allocator-
bedingungen; allein das Laden der PBF ist nun 14,82 s schneller. Die komplette
Wall-Zeit-Differenz darf deshalb nicht der Modelländerung zugerechnet werden.

RSS wurde alle 50 ms über den gesamten Prozessbaum einschließlich osmium und
Rust abgetastet; gemeinsame Seiten können mehrfach zählen, kurze Spitzen
fehlen. Die neue Spitze ist 5.679.308.800 Bytes, praktisch unverändert gegenüber
5.676.474.368 Bytes zuvor. Der Speicherwächter löste nicht aus. Es liefen keine
parallelen Builds/Tests. Die Messung ist eine Auswahl von drei Diagrammen,
keine Abnahme aller Katalogdiagramme.

Vollständige Messpunkte, Quell-/Worker-/Eingabeprüfsummen, Aufrufargumente und
Artefaktprüfsummen: `migration-proofs/niedersachsen-route-index-20261016.json`.
Native bleibt gegenüber der Python-Baseline langsamer und benötigt mehr
abgetastete RSS. Python bleibt Standard. Nächste Arbeit ist die Verringerung
der großen internen JSON-Pakete/Kopien; besonders die Oker-Zweigstufe mit
7,99 s bleibt ein messbarer Kostenpunkt.
