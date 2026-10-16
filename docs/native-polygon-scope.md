# Niedersachsen-Abnahme: begrenzte Polygonpakete

Die echte Geofabrik-Datei `niedersachsen-261015.osm.pbf` (508.022.013 Bytes,
Replikationsstand 2026-10-15 20:21 UTC) hat eine Laufzeitregression aufgedeckt.
Die veröffentlichte MD5 stimmt; SHA-256 und vollständige Messdaten stehen in
`migration-proofs/niedersachsen-native-20261016.json`.

Bei einem Worker und den drei ausgewählten Diagrammen Elbe (Q1644), Oker
(Q701512) und Mühlengraben (Q89992007) gelang der Python-Build in 114,58 s.
Native benötigte 596,38 s und scheiterte an der Elbe mit dem regulären
300-Sekunden-Anfragelimit. Die Oker-Merkmalsmontage allein brauchte 141,09 s.
Oker und Mühlengraben lieferten bereits bytegleiches JSON, SVG und GeoJSON.
Dies ist ein fehlgeschlagener Abnahmelauf, kein gültiger Geschwindigkeitsgewinn.

Die RSS-Summe des gesamten Regional-Prozessbaums einschließlich osmium und
nativer Worker wurde alle 50 ms abgetastet. Ihre Spitze lag bei 4,19 GiB
(Python) beziehungsweise 5,27 GiB (fehlgeschlagener nativer Lauf). Das Sampling
kann kurze Spitzen verpassen und gemeinsame Seiten mehrfach zählen. Beide
Läufe blieben unter dem Schutzlimit der 8-GiB-Umgebung. Es sind Einzelwerte,
keine statistisch abgesicherten Mediane.

Die native Polygonkomposition bereitete für jede Fläche sämtliche Knoten und
Ways des Eingabedatensatzes erneut auf. Der ausgewählte Elbe-Datensatz enthält
415.114 Knoten, 21.764 Ways und 879 Relationen. Die gehaltene Komposition
übergibt jetzt nur Pfadkoordinaten und die Ways/Knoten des jeweiligen Polygons.
Die vorhandene GEOS-Geometrie, Ring-/Lochmontage und Projektion bleiben gleich;
der unabhängige Standalone-Eingabevertrag bleibt strikt. Haupt- und Seitenrouten
verwenden dieselbe begrenzte Komposition.

## Ergebnis nach Korrektur

Der vollständige native Wiederholungslauf beendet alle drei Diagramme ohne
Fehler in 195,06 s. Die abgetastete Prozessbaum-RSS-Spitze beträgt 5,29 GiB.
Alle neun Diagrammdateien (JSON/SVG/GeoJSON) sowie Manifest, Gesamtkatalog und
Web-Index sind bytegleich mit Python. Der gesonderte Elbe-Modellvergleich
stimmt in sämtlichen Feldern überein; er benötigt nativ 31,25 s gegenüber
6,93 s mit Python. Im vollständigen Build fällt die Oker-Merkmalsstufe von
141,09 auf 7,85 s. Der Elbe-Timeout tritt nicht mehr auf.

Die Ergebnisse sind einzelne Vergleichsläufe, keine Mediane. Die PBF-Ladezeit
variiert zwischen 57,7 und 76,9 s; Cache-/Allocatorbedingungen unterscheiden
sich. Native ist in diesem Lauf weiterhin insgesamt langsamer und benötigt
mehr abgetastete RSS. Eine Leistungsabnahme oder ein nativer RAM-Vorteil ist
nicht nachgewiesen. Datenbeschaffung, Paketerzeugung und weitere interne
Kopien/Indizes bleiben Optimierungsarbeit; Python bleibt Standard.

Eine Wiederholung wurde durch einen zu konservativen Messwächter vorzeitig
abgebrochen, weil dieser freigebbaren Dateicache mitzählte. Diese Messung und
ein separater Diagnoselauf sind ausgeschlossen. Der abschließende Lauf schützt
anhand von cgroup `anon+kernel+shmem`; freigebbarer Dateicache zählt dabei nicht.
Er wurde ohne parallele Builds/Tests ausgeführt, der Wächter löste nicht aus.

590 gezielte Release-Tests für Polygongeometrie, Merkmale, Zweige, vollständige
Modelle und CLI-/Regionalintegration, 35 Rust-Tests, rustfmt und Clippy mit
`-D warnings` bestehen. Die gesamte Python-Suite wurde für diese drei nativen
Dateien nicht erneut ausgeführt. Der reale Vergleich ist auf diese drei
Diagramme begrenzt; Geofabrik-Grenzen und vorhandene OSM-QA-Befunde bleiben
bestehen.
