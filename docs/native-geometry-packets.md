# Begrenzte interne Geometriepakete

Die gehaltene Haupt- und Seitenmerkmalsmontage erstellt für Flächen, Bauwerke
und Brücken keine vollständigen Datensatzkopien mehr. Die Berechnungsroutinen
und ihre Standalone-Verträge bleiben bestehen; nur die Pakete der gehaltenen
Komposition werden auf benötigte Daten begrenzt.

- Durchflussflächen: Wasserflächen-/Schnellenkandidaten in bisheriger
  Kandidatenreihenfolge, Mitglieder gewählter Multipolygone und Pfadkoordinaten.
  Die globale Unterdrückung von Mitglieds-Ways auf Seitenrouten bleibt erhalten.
- Bauwerke: Ways/Relationen mit passenden Regeln, Mitglieder dieser Relationen,
  Ways/Relationen der durchflossenen Wasserflächen sowie deren Koordinaten.
  Dadurch bleiben auch unmarkierte Dammmitglieder und Wasserflächengrenzen
  verfügbar. Explizite Relationsknoten und Passage-Endknoten bleiben enthalten.
- Kreuzungen: Brücken-Ways einschließlich ihrer Koordinaten und Pfadsegmente.
  Die vorhandene Routine entscheidet weiterhin über Ausschluss von Haupt-Ways,
  Durchlässen, tatsächlichen Schnitt und Rundung.

Ways und Relationen behalten die Datensatzreihenfolge; Mitglieder behalten
ihre ursprüngliche Reihenfolge. Koordinaten sind reine ID-Nachschlagetabellen
und werden deterministisch nach ID sortiert. Fehlende Mitglieder/Koordinaten
werden nicht ergänzt. Die Reduktion verwendet keine neue räumliche Näherung.

Die Kandidatenauswahl prüft weiterhin Ways/Relationen pro Aufruf; sie hält noch
keinen vollständigen gemeinsamen Index für alle Merkmalsarten. Der komplette
Modellzustand und die übrigen internen JSON-Pakete bleiben weitere Kostenpunkte.

GitHub-CI wird auf Nutzerwunsch nicht als Prüf- oder Abschlussbedingung
verwendet. Lokale Validierung und reale Messungen folgen im Nachweis.

## Lokale Validierung

590 gezielte Release-Tests für Merkmale, Zweige, vollständige Modelle,
Polygongeometrie und CLI-/Regionalintegration bestehen (71,05 s). 35 Rust-Tests
und Clippy für alle Targets mit `-D warnings` bestehen ebenfalls. Die gesamte
Python-Suite wurde für diese begrenzte Paketänderung nicht erneut ausgeführt.

Derselbe gespeicherte Niedersachsen-Elbe-Datensatz wurde ohne parallele
Builds/Tests abwechselnd mit altem und neuem Release-Worker geprüft. Alle vier
Modelle stimmen in sämtlichen Feldern mit Python überein. Bisheriger Worker:
16,21 / 15,46 s; neuer Worker: 14,00 / 13,54 s. Die Merkmalsstufe benötigt
2,51 / 2,45 s statt 4,19 / 3,70 s. Es sind zwei Messpunkte pro Version,
keine umfassende statistische Leistungsabnahme und keine eigene RSS-Messung.

## Vollständiger PBF-Build mit drei ausgewählten Diagrammen

Die gleiche Geofabrik-PBF `niedersachsen-261015.osm.pbf` wurde vollständig
importiert, SHA-256 anschließend erneut bestätigt. Ein Worker, Metro-Layout,
Elbe Q1644, Oker Q701512, Mühlengraben Q89992007. Drei neue Diagramme, keine
Wiederverwendung, keine Fehler, 12.089 Kataloggewässer. Alle neun Diagrammdateien
(JSON/SVG/GeoJSON), Manifest, Gesamtkatalog und Web-Index sind bytegleich
mit der Python-Baseline.

| Phase | Bisherige Pakete | Begrenzte Pakete |
| --- | ---: | ---: |
| CLI-Gesamtzeit | 145,11 s | 183,91 s |
| PBF-Laden | 62,06 s | 69,53 s |
| Indexphase vor den Modellen | 12,29 s | 36,69 s |
| Elbe-Merkmalsstufe | 3,56 s | 2,59 s |
| Oker-Zweigstufe | 7,99 s | 4,12 s |
| Abschlussphase | 24,90 s | 31,19 s |
| Abgetastete Prozessbaum-RSS | 5,29 GiB | 5,30 GiB |

Die gesamte Laufzeit verbessert sich in diesem Einzellauf nicht. Insbesondere
die von dieser Änderung unberührte Indexphase vor den Modellen ist deutlich
langsamer. Die genaue Ursache der unterschiedlichen Ausführungsbedingungen
wurde nicht bestimmt; es wird kein gesamter Laufzeitgewinn behauptet.
Die Oker-Zweigstufe ist etwa halb so lang; die gesamte Oker-Verarbeitung
benötigt 12,50 statt 15,23 s. Der direkte abwechselnde Elbe-Modellvergleich
oben trennt die Modelländerung von PBF- und Indexschwankungen.

Die RSS-Spitze von 5.690.368.000 Bytes ist praktisch unverändert gegenüber
5.679.308.800 Bytes. Sie erfasst den gesamten Regional-Prozessbaum einschließlich
osmium und Rust in 50-ms-Abständen, kann gemeinsame Seiten mehrfach zählen
und kurze Spitzen verpassen. Kein Schutzabbruch, keine parallelen Builds/Tests.
Die Auswahl umfasst drei Diagramme, keine Abnahme aller Katalogdiagramme.

Quellstand `ec3cc11b0e8b7a65d241f114b3d7602edb546392`, Tree
`bf68c00fffabd19f851d3b73273faefced19873b`. Vollständige Messpunkte,
Quell-/Worker-/Eingabeprüfsummen und Artefaktvergleich:
`migration-proofs/niedersachsen-geometry-packets-20261016.json`.
Python benötigt im direkten Elbe-Vergleich 5,94 s; native bleibt langsamer.
Die Python-Baseline des regionalen Builds bleibt bei 114,58 s und 4,19 GiB.
Python bleibt Standard; eine umfassende Leistungs-/RAM-Abnahme bleibt offen.
