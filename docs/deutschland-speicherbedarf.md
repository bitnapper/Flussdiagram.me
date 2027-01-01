# Deutschland-Build auf Megatherium, 25. und 26. Dezember 2026

> Die Exportversuche dokumentieren den damaligen Stand. Aktuelle Anleitungen zur [Größenmessung](build-size.md) und [Veröffentlichung](../WEB.md) beschreiben den heutigen Build.

Der vollständige [Geofabrik-Extrakt für Deutschland](https://download.geofabrik.de/europe/germany/germany-261224.osm.pbf)
vom 24. Dezember 2026 um 21:21:14 UTC enthält 4.909.325.553 Bytes.
Die MD5-Prüfsumme stimmt mit `f72ed8611df23f12382edea4b83e5a0c` überein.
Der Test lief auf einem Mac mit 8 GiB RAM im Branch
`feature/compact-web-publication` auf Basis von `72feb25` mit den lokalen
Änderungen an der Veröffentlichung. Vier Worker verarbeiteten jeweils bis
zu vier Flüsse pro Batch. Es gab keine geografische oder manuelle Vorauswahl.

## Erster Test vor Anpassung der Schätzung

| Schritt | Dauer | Höchste gemessene RSS im Prozessbaum |
| --- | ---: | ---: |
| Erster Lauf mit 3.072 MiB Schätzbudget bis zum Abbruch | 44 min 46 s | 758,53 MiB |
| Fortsetzung mit 6.144 MiB und gespeicherten Flussmodellen | 24 min 26 s | 725,41 MiB |
| Separater gzip-Export | 4 min 29 s | 72,22 MiB |

Die drei Schritte dauerten zusammen 73 min 41 s ohne Download, Pausen und
nachträgliche Überprüfung. Der Download dauerte 23 min 39 s.
Die Zeiten enthalten die erneute Vorbereitung der regionalen Daten beim
zweiten Lauf. Es wurde kein durchgehender Erstlauf mit 6.144 MiB gemessen.

Die Messung summierte etwa alle 200 ms die RSS der CLI und ihrer Kindprozesse.
Kurzzeitige Spitzen können fehlen und gemeinsam genutzte Seiten mehrfach
gezählt werden. Der freie Platz auf dem Volume sank nach dem Download von
91,35 auf mindestens 78,22 GiB. Die maximale Differenz von 13,13 GiB umfasst
temporäre Dateien, Ausgaben und mögliche parallele Änderungen am Dateisystem.
Mit Eingabedatei waren es rund 17,70 GiB. Hardlinks zwischen Build und
Website teilen sich Speicherplatz.

## Ergebnis

Der Import lieferte 22.480.928 Knoten, 2.682.116 Wege und 26.200 Relationen.
Von 88.076 Flüssen wurden 88.072 erfolgreich berechnet und im zweiten Lauf
wiederverwendet. Für Q130376240 und Q23747684 fehlten laut Fehlerbericht
Kanten des Hauptlaufs im Extrakt. Kleine Schweimke (Q258109) und Baggerelbe
Derben (Q91891598) waren bereits im Projekt zurückgestellt.
Mit 27.553 stehenden Gewässern ergeben sich 115.625 Detailseiten und
858 Kartenkacheln. Alle Zähler für zurückgehaltene Daten im Abschlussbericht
standen auf null.

| Dateibestand | Dateien | Inhalt | Belegte Dateiblöcke |
| --- | ---: | ---: | ---: |
| Lokales Verzeichnis site einschließlich internem Status | 463.668 | 4,32 GiB | 5,18 GiB |
| Kompakter Export mit gzip | 463.666 | 947,31 MiB | 2,16 GiB |

Der Export spart 78,6 % der Dateiinhalte und 58,4 % der belegten Dateiblöcke.
Die Zahlen beziehen sich auf dieses Dateisystem. Der interne Status allein
belegt 60,32 MiB und ist auch beim regulären Upload ausgeschlossen.
Der gzip-Export benötigt die in [WEB.md](../WEB.md) beschriebene
Serverkonfiguration. Der Test umfasst keine Veröffentlichung auf dem Server.

Die Kontrolle umfasste alle 463.666 Exportdateien. Bei 88.072 Flussmodellen
wurden die JSON-Inhalte nach Entfernen von `main_path` verglichen.
Bei 88.072 SVG-Dateien wurde das gemeinsame Stylesheet wieder eingesetzt.
Die rekonstruierten SVGs und die übrigen übernommenen Dateien stimmten
mit den SHA-256-Prüfsummen im Build-Bericht überein. Das separate Stylesheet
wurde zusätzlich gegen seinen inhaltsabhängigen Dateinamen geprüft.

## Ursache des ersten Abbruchs

Die Planung der stehenden Gewässer schätzte 4.420.228.656 Bytes (4,12 GiB).
Der erste Lauf scheiterte an dieser Prüfung. Im zweiten Lauf meldete der
zuständige Rust-Prozess bis zum Abschluss der Planung höchstens 511,3 MiB
RSS, bis zur Ausgabe der Gewässerdateien 523,7 MiB.
Die damalige Schätzung zählte auch auf die SSD ausgelagerte Datensätze mit Faktor 16.

Der Gesamtkatalog erreichte 246,32 MiB und das Manifest 59,74 MiB.
Die neue 8-GiB-Grenze musste für Deutschland nicht ausgeschöpft werden.
Der Lauf belegt keine Obergrenze für den RAM-Bedarf von Europa.

## Kontrolllauf mit korrigierter Schätzung

Am 26. Dezember lief der vollständige Deutschland-Build in einem leeren
Ausgabeverzeichnis mit 3.072 MiB Budget in 55 min 32 s ohne Wiederanlauf
durch. Am höchsten Messpunkt erreichte der Prozessbaum 795,66 MiB RSS.
Während des Builds sank der freie Platz um bis zu 9,17 GiB. Die Eingabedatei
lag bereits auf der SSD.

Die Schätzung für den Wasserflächenplan sank von 4.420.228.656 auf
255.248.162 Bytes (243,42 MiB). Der Rust-Prozess meldete bis zum Abschluss
dieser Phase 531,7 MiB Spitzen-RSS einschließlich regionaler Daten.
Die Änderung korrigiert die Budgetprüfung. Eine Senkung der gemessenen
Spitzen-RSS lässt sich daraus nicht ableiten.

Alle 88.072 erfolgreichen Flüsse wurden neu berechnet. Die beiden Fehler
und die zwei zurückgestellten Fälle blieben unverändert. Der Vergleich der
463.667 Dateieinträge beider Build-Berichte ergab nur unterschiedliche
Build-Zeitstempel in impressum.html und statistik.html. Sämtliche
Retained-Zähler standen am Ende auf null.

## Optionales SquashFS-Abbild

Das [Verpacken des geprüften gzip-Exports](../WEB.md#optional-read-only-filesystem-image)
mit SquashFS 4.7.5 dauerte 57,89 s. Das Abbild misst 948.301.824 Bytes
(904,37 MiB). Nach Freigabe der zunächst vorreservierten Blöcke belegt
es auf der SSD ebenfalls 904,37 MiB. Das spart 59,1 % gegenüber dem
gzip-Verzeichnis und 83,0 % gegenüber dem ursprünglichen lokalen site-Bestand.
Alle 463.666 enthaltenen Dateien wurden mit unsquashfs ausgelesen und
bytegenau gegen den gzip-Export geprüft. Die Messung betrifft die lokale
Datei. Ein Serverbetrieb mit eingehängtem Abbild wurde nicht getestet.
