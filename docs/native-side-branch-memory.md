# Weniger temporäre Kopien im Seitennetz- und Astaufbau

Der Wiederholungstest nach #546 verarbeitet drei reale Subsets dreimal im
selben Prozess. Alle Modell-Hashes stimmen überein, alle Store-Bestände sind
nach Freigabe leer, Swap bleibt null. Das Prozessmaximum erreicht bereits in
Runde 1 rund 3,75 GiB und steigt danach nicht weiter. Der RSS nach jeder ganzen
Runde liegt bei 3144, 3055 und 3144 MiB. Das spricht für Wiederverwendung,
beweist aber keine Leak-Freiheit des gesamten regionalen Builds.

Diese Änderung reduziert zusätzliche Kopien innerhalb der beiden Modellphasen:

- Seitennetz-Graphanfragen übernehmen fertige Way-/Kanten-JSON-Arrays direkt.
  Die vorbereitete Kantenliste wird konsumiert; der temporäre Graph-Response
  wird vor Orientierung und Pfadsuche freigegeben.
- Gruppierte Pfadkandidaten referenzieren die vorhandenen Kandidaten. Ihre
  Reihenfolge und die Auswahlindizes bleiben erhalten.
- Der wiederverwendete Metadatenkontext übernimmt seine Eingabearrays einmalig.
  Der Referenzpfad ohne Wiederverwendung behält seine benötigten Eingaben.
  Metadaten-Pfadanfragen übernehmen das jeweils fertige Array.
- Die Astfilterung leiht vorhandene Seitennetz-/Transferäste aus und kopiert nur
  die tatsächlich ausgewählten Äste einmal in das neue Ergebnis. Zuvor wurden
  erst alle Äste und dann die ausgewählten Äste nochmals kopiert.
- Filter- und Direktastanfragen übernehmen ihre JSON-Arrays. Direkte Äste und
  Untergrund-Ergebnisse werden aus ihren temporären Antworten verschoben.

Hydrologische Auswahl, Reihenfolge, Entfernungen, Konfiguration und öffentliche
Schemas bleiben unverändert. Keine Allocator-, Threadpool- oder Budgetänderung.
Die Höhe einer realen RSS-/Laufzeitersparnis ist erst mit Messung belegt.

## Vergleich mit vorhandenen Subsets

```sh
cargo build --release --locked \
  --manifest-path rust/catalogue-geometry/Cargo.toml && \
PYTHONPATH=src python scripts/diagnose-side-routes.py profile \
  --previous side-route-ab/comparison.json \
  --worker rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --allow-worker-change \
  --native-cache-mib 18830 \
  --output-dir side-route-branch-memory
```

Der neue Ausgabeordner muss noch nicht existieren. Benötigt werden ausschließlich
die vorhandene A/B-Referenz und deren drei Subset-Dateien; kein voller DACH-Lauf.
`side-route-branch-memory/phases.json` lässt sich mit dem isolierten Profil nach
#545 vergleichen. Die vollständigen Prefix-/Seitennetz-/Endmodell-Hashes werden
automatisch gegen die ursprüngliche Referenz geprüft. Isolierte Profile enthalten
keine regionalen Indizes und keinen produktiven Threadpool; Diagnose-Hashes
erzeugen selbst temporäre Modellkopien. Kein Rückschluss auf den gesamten
DACH-RSS allein aus diesem Test.

## Lokale Validierung

111 Rust-Tests und 414 Python-Tests bestanden, ohne übersprungene Tests.
Die Python-Auswahl umfasst Seitennetze, Äste, Metadaten-/Routen-/Untergrund-
Wiederverwendung, vollständige Modelle und wiederholte Lebenszyklen im selben
Rust-Prozess. Getestet wurde das neu gebaute Debug-Binary; ein Release-Profil
mit den großen realen Subsets steht noch aus.

## Saarland auf macOS (20. Dezember 2026)

Die Metadatenaufbereitung erfasst nur gerichtete Kanten aus den Kandidaten
und ihren Alternativen, die zugehörigen Ways und deren Gewässerrelationen.
Von ausgewählten Relationen bleiben alle Mitglieder erhalten. Orientierung,
Pfadsuche und Geometrie arbeiten weiterhin mit dem vollständigen Teilgraphen.

Einzelmessungen mit Release-Binary, einem Worker, 512 MiB Cache, aktivem
Speichertrace und ohne amtliche Einzugsgebiete. PBF-SHA256
`7f05e31b548e0bc91675a7f9798703095048824cdd408ddc2eecc0047fe58cb2`.

| Variante | Batchgröße | Peak-RSS Modellprozess | Gesamtdauer |
| --- | ---: | ---: | ---: |
| Referenz | 4 | 306,6 MiB | 47,43 s |
| Referenz | 1 | 299,8 MiB | 51,69 s |
| Gefilterte Metadaten | 4 | 303,3 MiB | 47,15 s |

Bei Q153972 stieg der RSS am Ende des Seitennetzaufbaus von 239,2 auf
246,4 MiB. Der kleine Unterschied beim Gesamtmaximum lässt keine belastbare
Aussage über Einsparungen zu. Alle 824 erzeugten Flussmodelle, GeoJSON- und
SVG-Dateien waren bytegleich. Q1592334 hatte in allen Läufen keine
Hauptflusskanten. Die Messung erfasst pro Prozess den Höchststand, keine
Summe über Prozesse. Für weitere Messungen Pfadsuche und Graphaufbau
getrennt erfassen.

### Kanalprüfung mit geliehenen Daten

Die Kanalprüfung verwendet die bereits eingelesenen Ways, Relationen und
Graphkanten. Die temporären Indizes und der ursprüngliche Kantenvektor
werden direkt nach der Kandidatensuche freigegeben. Erst beim ersten
Kandidaten mit belegten Kanten entsteht ein typisierter Graph. Weitere
Kandidaten ersetzen darin alle kursabhängigen Felder. Zur Abschlussprüfung
werden nur die Ways des Kanals und des aufnehmenden Gewässers übergeben.

Mit derselben Saarland-Konfiguration (Batchgröße 4) sank der Peak-RSS des
Modellprozesses gegenüber der Variante mit gefilterten Metadaten von
303,3 auf 267,6 MiB (11,8 %). Die Laufzeit betrug 49,48 statt 47,15 s.
Beide Werte stammen aus Einzelläufen. Der neue Lauf schreibt zusätzliche
Trace-Ereignisse. Bei Q153972 stieg der RSS zwischen `side_graph_ready`
und `side_orientation_done` von 193,7 auf 197,5 MiB. Nach Freigabe des
regionalen Datensatzes blieben 265,8 MiB resident. Das Betriebssystem
kann den Speicher beim Ende des isolierten Modellprozesses zurückgewinnen.

Der Vergleich aller 825 Ergebnisstatus und der 2472 Flussdateien (JSON,
GeoJSON, SVG) ergab keine Änderungen. Der Test mit zwei umgekehrt
gerichteten Kanälen prüft die unabhängige Kantenauswahl und den Erhalt
des ursprünglichen Graphen.

### Direkte Zuflüsse und Speicherfreigabe unter macOS

Die direkte Astberechnung liest Kanten, IDs, Entfernungen und Stationen
aus dem Modell ohne temporäre JSON-Anfrage. Sie übernimmt nur Ways mit
Kontakt zum Hauptpfad, die nicht schon durch Hauptlauf, Elterngewässer,
Seitennetze oder Überleitungen abgedeckt sind. Die Relationsdaten werden
auf die Mitgliedschaften dieser Ways begrenzt. Die Kanten verwenden ihre
vorhandenen Way-ID-Vektoren weiter. Die Messpunkte `direct_branches_begin`
und `direct_branches_end` umschließen die Berechnung.

Versuch auf Megatherium mit der obigen Saarland-Konfiguration und einem
Worker. Ohne Eingriff lag der Peak-RSS des Modellprozesses bei 256,2 MiB
(46,92 s). Im Vergleichslauf forderte der Prozess nach je 16 Batches und
nach Freigabe des Datensatzes über `malloc_zone_pressure_relief(NULL, 0)`
die Rückgabe freier Seiten aller Zonen an. Alle 13 Aufrufe meldeten null
Bytes und unveränderte RSS-Werte. Der Lauf erreichte 261,0 MiB (45,96 s).
Der Aufruf wurde wieder entfernt. Die Messung gilt für diesen Build und
Speicherzustand. Die Store-Zähler am Ende sind null, erfassen aber weder
den gesamten Heap noch die Speicherrückgabe an macOS.

Der Kontrolllauf nach Ausbau des Experiments erreichte 267,3 MiB in
46,16 s. Gegenüber 267,6 MiB vor der Änderung ist damit keine verlässliche
weitere Senkung der Prozessspitze belegt. Alle 23 direkten Testfälle
ergaben identische Modellinhalte. Ergebnisstatus und alle 2472 Flussdateien
des regionalen Builds stimmten ebenfalls mit der Referenz überein.

### Dateibasierte Koordinaten

Vergleich im selben Release-Binary mit Saarland, einem Worker, vier
Modellen pro Batch und aktiviertem Speichertrace. Je Variante ein Lauf.
Die Option ist in [der regionalen CLI](native-regional-cli.md#dateibasierte-knotenkoordinaten-experimentell)
beschrieben. Der Modellprozess verwendet für 122.996 Knoten eine 2.951.904
Bytes große temporäre Datei. Der Finalisierungsprozess bleibt unverändert.

| Modellprozess | Hash-Tabelle | Dateibasierter Import |
| --- | ---: | ---: |
| RSS nach Import | 46,1 MiB | 30,8 MiB |
| RSS nach Indexaufbau | 62,0 MiB | 54,9 MiB |
| Maximaler RSS | 258,5 MiB | 249,8 MiB |
| RSS nach Freigabe des Datensatzes | 256,7 MiB | 245,2 MiB |
| Gesamtdauer einschließlich Finalisierung | 46,34 s | 45,40 s |

Der vorherige Versuch mit nachträglichem Auslagern der Hash-Tabelle lag
nach dem Import noch bei 45,5 MiB. Der direkte Schreibpfad vermeidet diese
vorübergehende vollständige Tabelle bei sortierten Eingaben. Alle 825
Statuswerte und 2.472 Flussdateien stimmen mit der Heap-Variante und dem
vorherigen Stand überein. Vor einer Änderung der Voreinstellung sollten
größere und überlappende Extrakte mit mehreren Workern vermessen werden.

### Temporäres Archiv für Ways und Relationen

Ein Worker, vier Modelle je Batch, Koordinaten dateibasiert, Speichertrace
aktiv. Der Versuch mit Bayern verwendet den vollständigen Extrakt als Quelle
und beschränkt die Zielauswahl auf 11.4,48.05,11.75,48.25 (Raum München).
Das Cachebudget betrug dort 3072 MiB, im Saarland 512 MiB.

| Gebiet | Modellspitze ohne / mit Archiv | Laufzeit ohne / mit Archiv | Archiv |
| --- | ---: | ---: | ---: |
| Saarland | 249,8 / 237,5 MiB | 45,40 / 46,11 s | 55,7 MiB |
| Bayern, 139 Ziele | 1800,1 / 1376,2 MiB | 66,22 / 65,16 s | 35,7 MiB |

Der Bayern-Kontrolllauf verwendete dasselbe Release-Binary. Ein früherer
Referenzlauf mit dem vorherigen Binary bei paralleler Kompilierung ergab
1264,9 MiB und 85,57 s. RSS hängt unter anderem von der Speicherauslastung
des Hosts ab. Die Einzelmessungen erlauben keine allgemeine Einsparprognose.
Die separate Finalisierung erreichte in Bayern 1310,1 bzw. 1305,2 MiB.
Alle 2472 Flussdateien im Saarland und 417 im Raum München waren bytegleich.
Der bekannte Saarland-Fehler Q1592334 blieb bestehen. Im Raum München
wurden alle 139 Ziele erfolgreich verarbeitet. Die Archivgröße wächst mit
der Summe der Teilnetze, auch bei gemeinsamen Wegen und Relationen.

### Dateibasierter Knoten-Weg-Index und gemeinsames Archiv

Im optionalen Archivmodus liegen Knoten-Weg-Paare sortiert in einer
temporären Datei. Je Knotenvorkommen werden beim Aufbau 16 Byte benötigt.
Das Betriebssystem kann eingeblendete Seiten im RAM halten. Wege und
Relationen werden pro Archiv jeweils einmal gespeichert und über
Dateibereiche referenziert.

Einzellauf mit denselben Eingaben wie oben, ein Worker und Batchgröße 4.
Die Archivgröße schließt den temporären Knoten-Weg-Index aus.

| Gebiet | Modellprozess Peak RSS | Laufzeit | Archiv |
| --- | ---: | ---: | ---: |
| Saarland | 246,6 MiB | 45,50 s | 22,0 MiB |
| Bayern, 139 Ziele im Raum München | 1517,2 MiB | 62,97 s | 24,8 MiB |

In Bayern sank die RSS beim fertigen Regionalindex von 1180,7 auf
865,3 MiB. Nach der Archivierung waren noch 724,3 MiB resident,
nach Aufbau des Flächenindex 1463,7 MiB (zuvor 1334,9 MiB).
Die separate Finalisierung erreichte 1308,8 MiB. Die Gesamtspitze
stieg in beiden Läufen. Als nächstes den Flächenindex untersuchen.
Alle 2889 Flussdateien waren bytegleich, die Status je Ziel unverändert.
Die Cache-Signatur berücksichtigt die Prüfsumme des jeweiligen Rust-Binarys.

### Sortierte Grenzknoten und optionales Flächenarchiv

Die Grenzknoten werden nach der Signaturberechnung direkt sortiert.
Damit entfällt die zusätzliche Koordinaten-HashMap. Mit
`FLUSSDIAGRAMME_AREA_ARCHIVE=1` werden die fertigen Polygone einzeln
als WKB archiviert und für die räumlichen Kandidaten je Abfragegruppe
geladen. Die übrigen beiden Speicherschalter waren in allen Läufen aktiv.

| Gebiet und Modus | RSS bei fertigem Gebietsindex | Modellprozess Peak RSS | Laufzeit |
| --- | ---: | ---: | ---: |
| Saarland vorher | 61,0 MiB | 246,6 MiB | 45,50 s |
| Saarland sortiert mit Archiv | 61,6 MiB | 240,6 MiB | 45,80 s |
| Bayern vorher | 1463,7 MiB | 1517,2 MiB | 62,97 s |
| Bayern sortiert ohne Flächenarchiv | 1396,6 MiB | 1443,5 MiB | 62,31 s |
| Bayern sortiert mit Flächenarchiv | 1286,4 MiB | 1330,7 MiB | 63,12 s |

Einzelmessungen mit einem Worker, Batchgröße 4, gesamter Bayern-PBF und
139 Zielen im Raum München bzw. allen 825 Saarland-Zielen. Die beiden
sortierten Bayern-Läufe verwendeten dasselbe Binary. Die separate
Finalisierung erreichte mit Archiv 1305,5 MiB. Der Grenzimport baut
weiterhin den vollständigen gefilterten PBF-Datensatz vor der Umwandlung
auf. Die Messung beim fertigen Index umfasst auch den vorangegangenen
Import und erlaubt keine Zuordnung des gesamten Zuwachses zu GEOS.

Alle 2889 Flussdateien waren bytegleich. Die Status je Fluss und die
gespeicherten Ergebniszeilen ohne Phasenzeiten blieben gleich. Der
bekannte Fehler Q1592334 im Saarland bestand weiterhin.

### Grenzknoten direkt aus der PBF in die temporäre Datei

Im Flächenarchivmodus verwendet der Polygonaufbau die beim Import
geschriebene Knotentabelle direkt. Bei aufsteigenden IDs entfallen
die Koordinaten-HashMap und die anschließende Kopie in einen Vektor.
Der Grenzimport verwirft ungenutzte Knoten-Tags in beiden Modi.

| Gebiet | Grenzknoten-Datei | RSS bei fertigem Gebietsindex | Modellprozess Peak RSS | Laufzeit |
| --- | ---: | ---: | ---: | ---: |
| Saarland | 1,0 MiB | 59,1 MiB | 239,4 MiB | 46,06 s |
| Bayern, 139 Ziele | 48,9 MiB | 1227,0 MiB | 1275,8 MiB | 62,73 s |

Einzellauf mit denselben drei Schaltern und Eingaben wie oben.
Im Bayern-Lauf sank die Spitze des Modellprozesses um 54,9 MiB.
Die separate Finalisierung erreichte 1305,2 MiB und ist nun der
Prozess mit der höchsten gemessenen RSS. Das Maximum der beiden
Prozessspitzen sank von 1330,7 auf 1305,2 MiB. Es ist keine Messung
der gleichzeitigen Gesamtspeichernutzung aller beteiligten Prozesse.
Alle 2889 Flussdateien waren bytegleich, die Status je Ziel unverändert.

### Finalisierung mit dateibasierten Knoten und früher Katalogfilterung

Die Finalisierung nutzt bei aktiviertem `FLUSSDIAGRAMME_MAPPED_NODES`
eine eigene temporäre Knotentabelle. Der erneute PBF-Import bleibt bei
fehlenden Cache-Treffern erforderlich. Die Gruppierung prüft Knoten direkt
in der vorhandenen Tabelle. Gewässerflächen benötigen nur die Kataloggeometrien
erfolgreicher Flüsse. Die Veröffentlichung prüft die Gebietsgrenze vor der
JSON-Erzeugung und gibt den Regionaldatensatz nach der Katalogbildung frei.

Einzelmessungen mit allen drei Schaltern, einem Worker und Batchgröße vier.
Bayern umfasst die vollständige PBF mit 139 Zielen im Raum München.

| Gebiet | Finalisierung Peak RSS vorher / nachher | Modellprozess Peak RSS vorher / nachher | Build vorher / nachher |
| --- | ---: | ---: | ---: |
| Saarland | 162,0 / 138,7 MiB | 239,4 / 236,3 MiB | 46,06 / 46,37 s |
| Bayern | 1305,2 / 787,6 MiB | 1275,8 / 1262,4 MiB | 62,73 / 61,84 s |

Der Bayern-Import zur Finalisierung endete bei 521,3 statt 945,6 MiB.
Im Modellprozess lag die Spitze bereits bei Fertigstellung des Gebietsindex.
Die Prozessspitzen sind separate Messungen. Alle 2889 Flussdateien,
veröffentlichten Gewässerdaten, Kataloge und Kacheln waren bytegleich.
Unterschiede betrafen interne Cache-Dateien und Zeitstempel im Impressum
und auf der Statistikseite. Der bekannte Fehler Q1592334 blieb bestehen.

### Grenzwege und Relationen direkt beim Import archivieren

Mit `FLUSSDIAGRAMME_AREA_ARCHIVE=1` schreibt der PBF-Import auch Wege
und Relationen in eine temporäre Datei. Die Polygonbildung liest die
Mitglieder pro Relation. Die Verzeichnisse und die aktuelle Relation
einschließlich ihrer Wege benötigen weiterhin RAM. Signaturberechnung
und Budgetprüfung lesen die Datei ebenfalls.

Einzellauf mit allen drei Speicherschaltern, einem Worker und Batchgröße
vier. Die Bayern-PBF wurde vollständig eingelesen, mit 139 Zielen im
Raum München. Das Saarland umfasste 825 Ziele.

| Gebiet | Grenzweg- und Relationsdatei | Modellprozess Peak RSS vorher / nachher | Build vorher / nachher |
| --- | ---: | ---: | ---: |
| Saarland | 2,0 MiB | 236,3 / 243,2 MiB | 46,37 / 46,20 s |
| Bayern | 32,2 MiB | 1262,4 / 1129,4 MiB | 61,84 / 62,16 s |

In Bayern sank die RSS beim fertigen Gebietsindex von 1213,5 auf
1080,6 MiB. Die separate Finalisierung erreichte 786,8 MiB. Im Saarland
lag die RSS beim fertigen Gebietsindex bei 58,1 statt 58,5 MiB. Die
spätere Spitze im Modellprozess stieg dort um 6,9 MiB. Die Einzelmessungen
erlauben keine allgemeine Einsparprognose.

Alle 963 Flächensignaturen stimmten überein. Alle 2889 Flussdateien,
Gewässerdaten, Kataloge und Kacheln waren bytegleich. Unterschiede
betrafen interne Cache-Dateien und Zeitstempel im Impressum und auf der
Statistikseite. Der bekannte Fehler Q1592334 blieb bestehen.

### Flächenaufbereitung als Vorlauf

Mit zusätzlich aktiviertem `FLUSSDIAGRAMME_AREA_PROCESS=1` beendet sich
der Prozess zur Polygonbildung vor dem regionalen Import. Die Übergabe
enthielt im Saarland 159 Polygone (382071 WKB-Bytes), in Bayern 4650
Polygone (38055860 WKB-Bytes). Die Zahlen sind einzelne RSS-Spitzen pro
Prozess, keine Messung des Gesamtspeichers aller beteiligten Prozesse.

| Gebiet und Modus | Vorlauf | Modellprozess | Finalisierung | Laufzeit |
| --- | ---: | ---: | ---: | ---: |
| Saarland mit Vorlauf | 13,7 MiB | 232,8 MiB | 145,3 MiB | 45,65 s |
| Bayern mit Vorlauf | 114,8 MiB | 1152,6 MiB | 778,5 MiB | 61,84 s |
| Bayern ohne Vorlauf, identisches Binary | entfällt | 1308,4 MiB | 783,9 MiB | 61,06 s |

Vollständige Bayern-PBF, 139 Ziele im Raum München, ein Worker,
Batchgröße vier. Der ältere Lauf ohne Vorlauf erreichte 1129,4 MiB
im Modellprozess. Wegen der Streuung ist der Vorteil von 155,8 MiB
im direkten Vergleich keine belastbare allgemeine Einsparung.
Im Saarland lag die vorherige Modellspitze bei 243,2 MiB.
Alle 2889 Flussdateien und 963 Flächensignaturen blieben gleich.
Die Unterschiede betrafen Zeitstempel im Impressum und auf der
Statistikseite sowie interne Cache-Dateien. Der Fehler Q1592334 blieb bestehen.

Die Logmeldung zum fertigen Flächenindex erscheint erst nach der
ersten Modellberechnung. Sie enthält daher auch deren Speicherbedarf.
Bei Q106588 stieg die RSS im Vorlaufversuch während der Netzprojektion
von 843,5 auf 1024,1 MiB. Vor der ersten Flächenabfrage waren beim
GeoJSON-Schritt bereits 1106,6 MiB resident.

### Netzprojektion direkt auf dem Teilnetz

Die native Modellberechnung verwendet die vorhandenen Koordinaten, Tags
und Wegverläufe. Sie übergibt typisierte Pfadsegmente und verarbeitet
Relationen einzeln. Für Regeln, die Tags voraussetzen, entfallen ungetaggte
Kandidaten. Bei unsortierten IDs prüft eine temporär sortierte ID-Liste
auf Duplikate. Die Reihenfolge der Quelldaten bleibt unverändert.

Bayern-PBF, 139 Ziele im Raum München, alle vier Schalter, ein Worker,
Batchgröße vier. Werte für den ersten Fluss Q106588 und den Modellprozess.

| Lauf | RSS vor / nach Projektion | Projektion | Modellprozess Peak RSS | Build |
| --- | ---: | ---: | ---: | ---: |
| Vorher | 843,5 / 1024,1 MiB | 91,2 ms | 1152,6 MiB | 61,84 s |
| Direktzugriff | 845,7 / 845,7 MiB | 25,4 ms | 1189,8 MiB | 61,81 s |
| Wiederholung | 1125,3 / 1125,3 MiB | 24,5 ms | 1468,7 MiB | 61,14 s |

Die beiden Messpunkte erfassen keine kurzzeitigen Allokationen dazwischen.
Die Gesamtspitze ist in beiden Läufen gestiegen. Schon vor der Projektion
unterscheiden sich die Wiederholungen um rund 280 MiB. Zwischen
`direct_branches_end` und `branches` stieg die RSS jeweils um etwa
160 MiB. Die genaue Ursache ist noch offen.

Im Saarland stieg die Modellspitze von 232,8 auf 243,6 MiB bei 46,00 s
Laufzeit. Alle 2889 Flussdateien, 963 Flächensignaturen, Gewässerdaten,
Kataloge und Kacheln blieben gleich. Unterschiede betrafen interne
Cache-Dateien und Zeitstempel im Impressum und auf der Statistikseite.
Der bekannte Fehler Q1592334 blieb bestehen.

### Eingrenzung der Daten für Seitenarme

Die Vorbereitung der Seitenarmereignisse übernimmt nur innere Knoten aktiver
Seitenarme und ihrer Alternativrouten. Ein Zufluss muss an einem solchen
Knoten enden. Deshalb werden nur dafür infrage kommende Fließgewässer und
deren Relationsmetadaten kopiert. Die Kantenlängen werden direkt aus dem
Graphen gelesen. Die zusätzliche JSON-Darstellung der Kanten entfällt.

Unter macOS ergänzt `FLUSSDIAGRAMME_TRACE_HEAP=1` bei aktivierter
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` jeden Messpunkt um
`heap_used_bytes` und `heap_allocated_bytes`. Diese Werte stammen aus
`malloc_zone_statistics` über alle Zonen. Sie messen belegten und
reservierten Heap-Speicher. Sie sind weder mit der RSS gleichzusetzen
noch zu dieser zu addieren. Dateimappings können ebenfalls resident sein.
Die Abfragen verlängern die Messläufe.

Bayern-PBF, 139 Ziele im Raum München, vier Speicherschalter, ein Worker,
Batchgröße vier. Bei Q106588 stieg die RSS zwischen `direct_branches_end`
und `branches` von 1236,3 auf 1239,8 MiB. Zuvor waren es in zwei Läufen
rund 160 MiB Zuwachs. Der belegte Heap sank im selben Abschnitt von
235,4 auf 220,6 MiB. Nach der ersten Gruppe waren 39,2 MiB Heap belegt
und 958,1 MiB reserviert, bei 1270,6 MiB RSS.

Im Diagnoselauf erreichte der Modellprozess 1301,9 MiB. Ein Versuch mit
`malloc_zone_pressure_relief` nach der Archivierung und nach Gruppen mit
mindestens 128 MiB Differenz zwischen reserviertem und belegtem Heap
erreichte 1295,3 MiB. Der Aufruf meldete keine freigegebenen Bytes und
wurde wieder entfernt. Im Saarland erreichte der Diagnoselauf 236,1 MiB.
Alle 2889 Flussdateien und 963 Flächensignaturen blieben gleich.

Der Abschlusslauf ohne Heap-Diagnose erreichte in Bayern 1287,7 MiB
bei 61,11 s. Bei Q106588 betrug die RSS-Differenz im untersuchten
Abschnitt 4,0 MiB. Alle 417 Flussdateien blieben bytegleich. Die Spitze
liegt innerhalb der bisherigen Streuung von 1189,8 bis 1468,7 MiB.

### Kurzlebige Prozesse pro Modellgruppe

Mit zusätzlich aktiviertem `FLUSSDIAGRAMME_BATCH_PROCESS=1`, einem Worker
und vier Flüssen pro Gruppe dauerte der Bayern-Lauf 62,98 s (zuvor 61,11 s).
Für 139 Ziele im Raum München starteten 35 Gruppenprozesse. Der
Koordinator erreichte 998,0 MiB und hielt am Ende noch 829,8 MiB RSS.
Das erste Kind erreichte 685,4 MiB, das zweite 42,6 MiB.

Eine Stichprobe über ps im Abstand von etwa 200 ms ergab maximal
1427,3 MiB summierte RSS von Koordinator und aktivem Kind gegenüber
1287,7 MiB Modellprozess-Spitze im letzten Lauf ohne Gruppentrennung.
Die Summe kann gemeinsam genutzte Seiten mehrfach zählen und zwischen
Messpunkten auftretende Spitzen übersehen. Der Versuch zeigt keine
zuverlässige Senkung des Spitzenbedarfs. Das Beenden der Kinder gibt
deren Speicher frei, während der regionale Koordinator bestehen bleibt.

Das Saarland benötigte 46,51 s für 825 Ziele. Der bekannte Fehler
Q1592334 blieb bestehen. Alle 2889 Flussdateien und 963 Flächensignaturen
stimmten mit dem Referenzlauf überein.

### Regionaler Vorlauf vor den Gruppenprozessen

Mit zusätzlich aktiviertem `FLUSSDIAGRAMME_REGION_PROCESS=1` endete die
regionale Vorbereitung vor der ersten Modellgruppe. Bayern-PBF, 139 Ziele
im Raum München, ein Worker und vier Flüsse pro Gruppe. Die höchste
beobachtete RSS-Summe aus Koordinator und aktivem Gruppenprozess sank von
1427,3 auf 851,4 MiB (ps-Stichproben etwa alle 200 ms). Gemeinsame Seiten
können doppelt zählen, kurze Spitzen zwischen Stichproben fehlen. Die
Messung erfasst ausschließlich die Gruppenphase.

Der regionale Vorlauf erreichte einzeln 998,7 MiB, die Finalisierung
776,1 MiB. Der Koordinator belegte direkt nach der Übergabe 33,2 MiB
und erreichte später 382,8 MiB. Laufzeiten vorher und nachher in Bayern
62,98 und 63,45 s, im Saarland 46,51 und 47,06 s. Alle 2889 Flussdateien
und 963 Flächensignaturen stimmten überein. Der bekannte Saarland-Fehler
Q1592334 blieb bestehen.

### Vollständiger Bayern-Lauf ohne Gebietseinschränkung

Alle sechs Speicherschalter aktiv, ein Worker, vier Ziele pro Gruppe,
3072 MiB Cachebudget, Layout metro. Der Build dauerte 1128,49 s.
Von 16042 Zielen in 4011 Gruppen wurden 16040 gerendert, zusätzlich
4661 stehende Gewässer veröffentlicht. Alle 48120 Flussdateien stimmten
in Größe und SHA-256 mit dem Abschlussbericht überein. Sämtliche
Zähler in `retained_after` waren null. Q130376240 und Q1644 scheiterten
beim Modellstart wegen fehlender Hauptflusskanten. Ein separater Lauf
mit denselben Eingabedaten ohne die sechs Schalter reproduzierte beide Fehler.

Die regionale Vorbereitung erreichte 1074,3 MiB RSS, der Koordinator
nach der Übergabe 50,7 MiB, maximal 620,2 MiB und nach dem letzten
Ziel 446,6 MiB. Bei aktivem Gruppenprozess lag die höchste beobachtete
RSS-Summe des Prozessbaums bei 987,6 MiB. Das Maximum über den gesamten
Lauf betrug 1885,2 MiB. Stichproben per ps etwa alle 200 ms können
kurze Spitzen verpassen und gemeinsam genutzte Seiten mehrfach zählen.

Die Finalisierung erreichte beim Einlesen der Daten für die Veröffentlichung
stehender Gewässer 1881,6 MiB. Bereits die Aufbereitung der Eingaben
erhöhte die RSS von 884,6 auf 1540,7 MiB. Diese Phase ist der nächste
Ansatzpunkt. Es gab keinen vollständigen Vergleichslauf ohne Optimierungen.

## Stehende Gewässer im Bayern-Replay

Zwei diagnostische Finalisierungen nutzten dieselben Flussartefakte aus
`dist-memory-fullbayern-4`, gemappte Knoten, einen Worker und 3072 MiB
Cachebudget. Die Messung umfasst keinen erneuten Bau der Flüsse.

Die native Vorbereitung liest die Knotenkoordinaten pro Polygon und prüft
gemeinsame Flussknoten direkt an den ursprünglichen Wegen. Die Veröffentlichung
kodiert und liest jeweils ein Gewässer und gibt dessen Modell anschließend frei.
Der vorbereitete Plan, die Ersatzgeometrien und die Katalogeinträge bleiben
weiterhin über mehrere Gewässer hinweg im Speicher.

| RSS des Rust-Prozesses in MiB | Vorher | Nachher |
| --- | ---: | ---: |
| Beginn der Eingabeaufbereitung | 1158,4 | 1158,8 |
| Ende der Eingabeaufbereitung | 1540,4 | 1242,9 |
| Ende des Geometrieindex-Aufbaus | 1782,7 | 1264,1 |
| Ende der Gewässerveröffentlichung vor Installation | 1534,5 | 1053,2 |
| Maximum bis einschließlich Installation | 1784,4 | 1436,2 |

Alle 13.984 öffentlichen Dateien für 4661 Gewässer mit 5633 Verbindungen
waren bytegleich. Im internen Cache unterschieden sich die Signatur,
die Laufzeit und der zugehörige Ergebnis-Hash. Die Einzelzeiten für
`waterbody_encode` und `waterbody_parse` sind nur eingeschränkt vergleichbar,
da die Verarbeitung der einzelnen Datensätze jetzt in `waterbody_publish`
fällt. Die gesamte Phase `waterbody_artifacts` dauerte 15,93 bzw. 16,37 s.
Während des zweiten Laufs liefen zeitweise Python-Tests.

Über die gesamte Finalisierung stieg das gemessene Maximum von 1784,4 auf
1857,7 MiB (+4,1 %). Im zweiten Lauf entstand die Spitze beim Kachelbau.
Dort bleiben der vollständige Katalog und alle zugeschnittenen Geometrien
bis zur Ausgabe der Kacheln gleichzeitig im Speicher. Ein einzelnes
Laufpaar belegt keine systematische Änderung des Gesamtmaximums.
Katalog und Manifest waren bytegleich.

## Kachelbau im Bayern-Replay

Der Kachelbau verbraucht die Eingabeobjekte der Reihe nach und schreibt
zugeschnittene Features in temporäre Dateien pro Kachel. Zur Ausgabe wird
jeweils eine Kachel gelesen und die temporäre Datei entfernt. Der vollständige
Katalog liegt zu Beginn weiterhin vor. Für die Fragmente wird temporärer
Plattenplatz in der Größenordnung der Kachelausgabe benötigt.

| Messpunkt | Vorher | Nachher |
| --- | ---: | ---: |
| RSS vor Kachelbau | 1511,0 MiB | 1648,3 MiB |
| Prozessmaximum bis Ende Kachelbau | 1857,7 MiB | 1720,7 MiB |
| Maximum der Finalisierung | 1857,7 MiB | 1808,0 MiB |
| Dauer Kachelbau | 3,15 s | 3,74 s |

Alle 194 Kacheln (48.503.894 Byte), Webindex, Katalog und Manifest waren
bytegleich. Im neuen Lauf entstand das Maximum bei der Aufbereitung der
Website-Objekte. Die unterschiedlichen Ausgangswerte und je ein Lauf pro
Version erlauben keine belastbare Prognose der Gesamtersparnis.

## Website im Bayern-Replay

Die Website liest nur die benötigten Manifestfelder. Der Objektindex
sammelt Schlüssel mit geliehenen Fluss-IDs und sortiert und dedupliziert
jeweils eine von 256 Teildateien. Der native Website-Build überspringt
Cache und Historie, die der eigenständige Export weiterhin ausgibt.

| Messpunkt | Vorher | Nachher |
| --- | ---: | ---: |
| RSS zu Beginn der Website-Phase | 1720,5 MiB | 1840,3 MiB |
| Anstieg bis zum Maximum | 87,5 MiB | 16,5 MiB |
| Maximum der Finalisierung | 1808,0 MiB | 1856,8 MiB |
| Website-Dauer | 11,59 s | 11,18 s |

83.303 von 83.305 öffentlichen Dateien waren bytegleich. In Impressum
und Statistik änderte sich nur der Build-Zeitstempel. Je ein Lauf mit
unterschiedlicher Ausgangs-RSS belegt keine Gesamtersparnis. Alle
Schlüssel und die kompakten Manifestdaten liegen zunächst im Speicher.

## Speicherrückgabe zwischen den Phasen auf megatherium

Unter macOS aktiviert `FLUSSDIAGRAMME_RELEASE_UNUSED=0` die Messung an
fünf Übergängen. Mit `1` wird zusätzlich `malloc_zone_pressure_relief(NULL, 0)`
aufgerufen. Ohne diese Einstellung bleiben Messung und Aufruf aus.
Andere Plattformen führen keinen dieser Schritte aus.

Bayern-Replay mit demselben Release-Build, einmal je Variante. Die Messung
erfolgte vor der Umstellung auf standardmäßig deaktivierte Diagnose.
Die Werte sind MiB. Der aktive Heap war an allen Messpunkten in beiden
Läufen gleich. Die RSS umfasst auch Speicher außerhalb des malloc-Heaps.

| Nach Phase | Aktiver Heap | RSS mit Aufruf | RSS ohne Aufruf |
| --- | ---: | ---: | ---: |
| Gewässer | 634,8 | 1517,5 | 1095,6 |
| Manifest | 674,7 | 1543,6 | 801,6 |
| Katalog | 379,0 | 1727,6 | 879,5 |
| Kacheln | 144,7 | 1761,5 | 847,5 |
| Website | 105,0 | 1636,2 | 584,0 |

Alle fünf Aufrufe meldeten 0 MiB Rückgabe und die jeweilige RSS blieb
unmittelbar unverändert. Die Maxima von 1774,4 und 1247,0 MiB erlauben
keinen kausalen Vergleich. Schon vor dem ersten Aufruf unterschieden
sich die RSS-Werte deutlich. Parallel liefen zeitweise Builds und Tests.
Beide Läufe übernahmen die zwei bestehenden Flussfehler. Bei allen 83.305
öffentlichen Dateien stimmten die Prüfsummen mit dem vorherigen Stand
überein, ausgenommen die Zeitstempel in Impressum und Statistik.

Der Supervisor trennt bereits Modellbau und Finalisierung. Für einen
weiteren Prozesswechsel bietet sich der Zeitpunkt nach dem Schreiben von
Manifest und Katalog an. Ab dort sind die regionalen Quelldaten entbehrlich.
Ein solcher Versuch muss auch den Speicher des Elternprozesses und den
Aufwand für das erneute Einlesen der Dateien erfassen.

## Prozesswechsel nach dem Katalogbau

Zwei aufeinanderfolgende Bayern-Replays ohne parallelen Build nutzten die
gleichen 16.042 Flussziele, gemappte Knoten und 3072 MiB Cachebudget.
Der neue Lauf erfolgte zuerst. Die Referenz verwendete das zuvor gesicherte
Release-Binary. Ein zusätzlicher Referenzlauf mit paralleler Kompilierung
wurde wegen der abweichenden Speicherlast nicht zum Vergleich herangezogen.

| Messpunkt | Vorher | Mit Prozesswechsel |
| --- | ---: | ---: |
| RSS am Ende des Katalogbaus | 1648,0 MiB | 1730,0 MiB |
| RSS am Ende des Kachelbaus | 1708,5 MiB | 660,8 MiB |
| RSS am Ende der Website-Phase | 1361,8 MiB | 694,8 MiB |
| Höchste beobachtete RSS-Summe im Prozessbaum | 2067,7 MiB | 2039,7 MiB |
| Dauer des Replays | 125,95 s | 125,01 s |

Der neue Lauf begann das erneute Einlesen mit 172,3 MiB RSS und beendete
es nach 0,328 s mit 495,8 MiB. Die Phasenwerte betreffen den jeweils aktiven
Rust-Prozess. Die RSS-Summe wurde mit ps etwa alle 200 ms erfasst und kann
gemeinsame Seiten mehrfach zählen oder kurze Spitzen verpassen. Beide
Gesamtmaxima entstanden beim PBF-Import mit osmium. Aus der Differenz von
28 MiB in einem Laufpaar lässt sich keine verlässliche Gesamtersparnis ableiten.

Die Berichte bestätigen 16.040 gerenderte Flüsse und zwei übernommene
Fehler. Bei den 83.305 öffentlichen Dateien stimmten alle Prüfsummen bis
auf Impressum und Statistik überein. Nach Entfernen des Build-Zeitstempels
waren auch diese beiden Dateien identisch.

## PBF-Import mit und ohne temporäre Datei

Zwei Bayern-Replays mit demselben Release-Binary und gemappten Knoten.
Zuerst wurde die temporäre Datei getestet, anschließend die Pipe. Die
RSS-Werte stammen aus der jeweiligen Stichprobe mit der höchsten RSS-Summe
während des Imports. Die Summe enthält auch Elternprozess und Shell.

| Messwert | Pipe | Temporäre Datei |
| --- | ---: | ---: |
| Importierender Rust-Prozess | 481,2 MiB | 55,5 MiB |
| osmium | 1661,5 MiB | 2088,3 MiB |
| Prozessbaum | 2146,0 MiB | 2218,6 MiB |
| Importdauer | 8,67 s | 9,51 s |

Die temporäre Datei belegte 40.037.638 Byte. Die RSS-Stichproben im
Abstand von etwa 200 ms können kurze Spitzen übersehen und geteilte
Seiten mehrfach zählen. Die gemessene Differenz in einem Laufpaar belegt
keine dauerhafte Änderung der Gesamtspitze. In separaten Filterläufen
reduzierten kleinere Warteschlangen die Spitze nicht reproduzierbar.
Ein einzelner Pool-Thread verlängerte die Filterdauer von 8,26 auf
23,48 Sekunden. Die Voreinstellungen von osmium bleiben unverändert.

## Nativer PBF-Filter im Bayern-Replay

Zwei aufeinanderfolgende Finalisierungen mit demselben Release-Binary
und gemappten Knoten, zuerst mit `FLUSSDIAGRAMME_NATIVE_PBF=1`, dann mit
dem osmium-Datenstrom. Während dieser Messungen liefen keine parallelen
Builds oder Tests. Die Flussmodelle wurden aus dem vorhandenen Bayern-Build
übernommen. Die Dauer ist daher keine Messung eines kompletten Neubaus.

| Messwert | osmium | Nativer Filter |
| --- | ---: | ---: |
| Maximale beobachtete RSS-Summe im Prozessbaum | 1951,7 MiB | 1627,3 MiB |
| PBF-Import | 8,80 s | 46,13 s |
| Gesamtes Replay | 121,05 s | 161,16 s |

Die RSS-Summe wurde etwa alle 200 ms mit ps erhoben. Kurzzeitige Spitzen
können fehlen und gemeinsame Seiten mehrfach gezählt sein. Ein Laufpaar
zeigt 16,6 % weniger Spitzenverbrauch und 33,1 % längere Laufzeit.
Der native Importprozess meldete maximal 763,8 MiB bis zum Importende.
Die spätere Finalisierung bestimmt nun die höchste beobachtete RSS-Summe.

Beide Läufe importierten 4.384.023 Knoten, 441.162 Wege und 3.571 Relationen.
Sie übernahmen 16.040 erfolgreiche Flüsse sowie die zwei bekannten Fehler.
Bei 83.303 der 83.305 öffentlichen Dateien stimmten die Prüfsummen überein.
Impressum und Statistik waren nach Entfernen des Build-Zeitstempels identisch.

## Blockindex für die native Wegeauswahl

Bayern-Replay mit gemappten Knoten und aktivem nativem PBF-Filter.
Vergleich mit der vorherigen nativen Variante, jeweils ein Lauf ohne
parallele Tests. Die Flussmodelle wurden wiederverwendet.

| Messwert | Vorher | Mit Blockindex |
| --- | ---: | ---: |
| Importdauer | 46,13 s | 33,39 s |
| Maximale RSS des Importprozesses bis Importende | 763,8 MiB | 762,2 MiB |
| Dauer des Replays | 161,16 s | 148,98 s |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1627,3 MiB | 1700,9 MiB |

Der Zwischenschritt las 1344 von 1500 Wegblöcken erneut. Reine
Knotenblöcke wurden dabei übersprungen. Die Verarbeitung der Weg-Tags
im ersten Durchlauf nutzt die Zeichenkettentabelle direkt. Der letzte
Durchlauf entfernt ungewählte Wege und Relationen vor der Tag-Aufbereitung.
Die Importzeit sank um 27,6 %. Das spätere Gesamtmaximum schwankte nach
oben. Aus diesem Laufpaar lässt sich keine Gesamtersparnis beim Speicher
ableiten. Die RSS-Summe wurde etwa alle 200 ms mit ps ermittelt.

Beide Berichte enthielten 16.040 erfolgreiche Flüsse und zwei bekannte
Fehler. Bei allen 83.305 öffentlichen Dateien stimmten die Prüfsummen
überein, ausgenommen Impressum und Statistik. Dort waren ausschließlich
die Build-Zeitstempel verschieden.

## Frühe Knotenauswahl im nativen PBF-Filter

Bayern-Replay mit Blockindex und gemappten Knoten, je ein Lauf ohne
parallele Tests. Die Flussmodelle wurden wiederverwendet.

| Messwert | Vorher | Mit früher Knotenauswahl |
| --- | ---: | ---: |
| Importdauer | 33,39 s | 30,00 s |
| Maximale RSS des Importprozesses bis Importende | 762,2 MiB | 766,2 MiB |
| Dauer des Replays | 148,98 s | 148,81 s |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1700,9 MiB | 1473,2 MiB |

Der Import dauerte 10,2 % weniger, bei weitgehend gleicher Gesamtzeit.
Die Spitze während des Imports sank nicht. Die niedrigere spätere
RSS-Summe im Prozessbaum lässt sich bei einem Laufpaar und den bisherigen
Schwankungen nicht eindeutig der Knotenauswahl zuschreiben. Die Messung
erfolgte per ps etwa alle 200 ms. Die beiden bekannten Flussfehler wurden
übernommen. Von 83.305 öffentlichen Dateien hatten 83.303 dieselben
Prüfsummen. Nur die Build-Zeitstempel in Impressum und Statistik wichen ab.

## Temporäre Übergabe der Region an die Finalisierung

Zwei vollständige Builds mit derselben Bayern-PBF und der Münchner
Auswahl 11.4,48.05,11.75,48.25. Beide nutzten den nativen PBF-Filter,
gemappte Knoten, separate Prozesse für Region, Modellgruppen und Grenzen,
3072 MiB Cachebudget und einen Worker. Der erste Lauf aktivierte
`FLUSSDIAGRAMME_FINALIZATION_ARCHIVE=1`, der zweite deaktivierte es.

| Messwert | Ohne Archiv | Mit Archiv |
| --- | ---: | ---: |
| Daten für die Finalisierung laden | 30,18 s | 1,74 s |
| Finalisierung insgesamt | 35,95 s | 7,80 s |
| Gesamtlauf ab Shell-Aufruf | 126,54 s | 101,23 s |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1187,6 MiB | 1008,9 MiB |

Das Schreiben der 270.343.850 Byte dauerte 1,17 s. Beim Wiederherstellen
kamen 105.216.552 Byte für die temporäre Koordinatentabelle hinzu.
Die separate Grenzaufbereitung dauerte in beiden Läufen rund 29,4 s.
Der Prozessbaum wurde mit ps etwa alle 200 ms abgetastet. Kurze Spitzen
können fehlen und geteilte Seiten mehrfach gezählt sein. Ein Laufpaar
erlaubt keine allgemeine Aussage über die Speichereinsparung.

Alle 139 Flüsse wurden erfolgreich gebaut. Die 226 Gewässerdateien
stimmten per SHA-256 überein. Unter 1186 öffentlichen Website-Dateien
unterschieden sich nur die Build-Zeitstempel in Impressum und Statistik.

## Gemeinsame Vorfilterung von Grenzen und Gewässern

Zwei vollständige Builds mit derselben Bayern-PBF und der Münchner
Auswahl 11.4,48.05,11.75,48.25. Beide nutzten den nativen PBF-Filter,
dateigestützte Knoten, getrennte Grenz-, Regional- und Modellgruppenprozesse
und das Archiv für die Finalisierung. Nur im ersten Lauf war
`FLUSSDIAGRAMME_SHARED_PBF=1` gesetzt. Ein Worker, 3072 MiB Cachebudget.

| Messwert | Getrennt | Gemeinsam |
| --- | ---: | ---: |
| Grenzaufbereitung einschließlich Vorfilterung | 29,32 s | 34,01 s |
| Regionaler Import | 30,29 s | 2,50 s |
| Beide Schritte zusammen | 59,61 s | 36,51 s |
| Laufzeit ab Shell-Aufruf | 99,62 s | 78,12 s |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1161,5 MiB | 1028,0 MiB |

Die gemeinsame Vorfilterung dauerte 29,84 s. Die temporären Blöcke
belegten 205.988.145 Byte. Der Vergleich erfasst je einen Lauf pro
Variante. Die RSS-Stichproben mit ps etwa alle 200 ms können kurze
Spitzen übersehen und gemeinsam genutzte Seiten mehrfach zählen.

Alle 139 Flüsse wurden erfolgreich gebaut. Die 226 Gewässerdateien
hatten identische Prüfsummen. Unter 1186 öffentlichen Website-Dateien
unterschieden sich nur die Build-Zeitstempel in Impressum und Statistik.

## Vollständiger Bayern-Build mit gemeinsamer Vorfilterung

Auf megatherium wurden zwei komplette Builds mit je 16.042 Flusszielen
verglichen. Beide nutzten die Bayern-PBF ohne regionale Einschränkung,
Metro-Layout, einen Worker, Vierergruppen, 3072 MiB Cachebudget und
Speicherprotokollierung. Die Referenz `dist-memory-fullbayern-4` enthielt
bereits die separaten Regional-, Flächen- und Gruppenprozesse, gemappte
Knoten sowie Regional- und Flächenarchiv. `dist-memory-allbayern-4` nutzte
zusätzlich die späteren Änderungen der Finalisierung sowie
`FLUSSDIAGRAMME_NATIVE_PBF=1`, `FLUSSDIAGRAMME_SHARED_PBF=1` und
`FLUSSDIAGRAMME_FINALIZATION_ARCHIVE=1`.

| Messwert | Frühere Referenz | Neuer Lauf |
| --- | ---: | ---: |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1885,2 MiB | 1543,8 MiB |
| Laufzeit ab Shell-Aufruf, gerundet | 18 min 48 s | 17 min 39 s |
| Finalisierung | 121,15 s | 108,01 s |
| Laden der Region für die Finalisierung | 9,09 s | 1,79 s |

Die beobachtete Spitze sank um 341,4 MiB (18,1 %), die Laufzeit um rund
69 s (6,1 %). Die Messung erfasst je einen Lauf pro Stand. Die RSS-Summe
wurde etwa alle 200 ms mit ps erhoben. Sie kann kurze Spitzen übersehen
und geteilte Seiten mehrfach zählen. Der Vergleich isoliert weder den
Effekt einzelner Änderungen noch die Differenz zu einem unveränderten Main.

Beide Berichte melden 4.384.023 Knoten, 441.162 Wege und 3.571 Relationen.
16.040 Flüsse wurden neu gerendert, 4661 stehende Gewässer veröffentlicht.
Für Q130376240 und Q1644 fehlten erneut Kanten des Hauptflusses.
Status und strukturelle QA stimmen überein. Alle 48.120 Flussdateien und
13.984 Gewässerdateien haben identische SHA-256-Prüfsummen. Unter 83.305
Website-Dateien unterschieden sich nur die Build-Zeitstempel in Impressum
und Statistik. Alle Zähler für zurückgehaltene Daten standen am Ende auf null.

## Manifest und Katalog eintragsweise schreiben

Die native Veröffentlichung schreibt die nach ID sortierten Flüsse direkt
ins Manifest und hängt die Gewässereinträge an. Die Katalogausgabe verarbeitet
jeweils eine Flussgeometrie und berechnet die Gesamtgrenzen während der Ausgabe.
Die Gruppierung, die Gewässerdaten aus dem Index sowie das spätere Einlesen
für den Kachelbau benötigen weiterhin Speicher.

Zwei Bayern-Finalisierungen mit denselben vorbereiteten Flussmodellen,
nativem PBF-Filter und gemappten Knoten, ohne parallele Kompilierung.
Der neue Lauf erfolgte zuerst. Es wurde kein kompletter Modellbau gemessen.

| Messwert | Vorher | Nachher |
| --- | ---: | ---: |
| Manifest und Katalog zusammen | 48,44 s | 42,52 s |
| RSS am Ende des Katalogbaus | 1740,1 MiB | 1382,8 MiB |
| Prozessmaximum bis Ende des Katalogbaus | 1740,1 MiB | 1567,4 MiB |
| Höchste beobachtete RSS-Summe im Prozessbaum | 1687,8 MiB | 1646,4 MiB |
| Gesamtes Replay | 144,86 s | 137,53 s |

Die Gewässerdateien werden jetzt während der Manifestphase verknüpft.
Die Summe beider Phasen ist daher aussagekräftiger als ihre Einzelzeiten.
Die Prozessbaum-Stichproben mit ps etwa alle 200 ms können kurze Spitzen
verpassen und gemeinsame Seiten mehrfach zählen. Die vom Betriebssystem
gemeldete Spitze eines einzelnen Prozesses kann dadurch über dem größten
Stichprobenwert liegen. Die Ergebnisse beruhen auf einem Laufpaar.

Beide Läufe übernahmen die zwei bekannten Flussfehler und erzeugten 20.703
Katalogeinträge und 194 Kacheln. Die Schätzung für das Speicherbudget blieb
bei 1.037.151.276 Byte. Bei 83.305 öffentlichen Dateien unterschieden sich
nur die Build-Zeitstempel in Impressum und Statistik.

### Kompakte Flussgeometrien für stehende Gewässer

Der native Build verarbeitet die ausgewählten Katalogeinträge einzeln.
Er hält die Geometrien als kompaktes GeoJSON pro Fluss bis zum Ende der
Gewässerveröffentlichung vor. Für den GEOS-Index wird jeweils eine Geometrie
dekodiert, für die Veröffentlichung nur die Flüsse des jeweiligen Gewässers.
Der räumliche Index benötigt weiterhin alle ausgewählten Linien gleichzeitig.
Das externe Worker-Format und die Berechnung des Speicherbudgets bleiben gleich.

Bayern, ein Laufpaar mit vorhandenen Flussmodellen und einem Worker
(Anfangsstand afterstream, neuer Stand compactwater).

| Messwert | Vorher | Nachher |
| --- | ---: | ---: |
| RSS-Spitze bis Ende der Gewässerphase | 1.550,9 MiB | 1.202,9 MiB |
| RSS-Spitze bis Ende der Katalogphase | 1.567,4 MiB | 1.257,2 MiB |
| Größte RSS-Stichprobe im Prozessbaum | 1.646,4 MiB | 1.336,2 MiB |
| Gewässerphase | 19,02 s | 17,92 s |
| Gesamte Finalisierung | 137,53 s | 138,84 s |

Alle 13.984 Gewässerdateien für 4.661 Gewässer sowie die Geometriebefunde
stimmten überein. Das geschätzte Planbudget blieb bei 851.528.672 Byte.
Bei 83.305 öffentlichen Dateien änderten sich nur die Build-Zeitstempel in
Impressum und Statistik. Beide Läufe übernahmen 16.040 erfolgreiche Flüsse
und die bekannten Fehler für Q130376240 und Q1644 (Exitcode 2).

### Verworfener Versuch mit räumlichen Grenzen im GEOS-Index

Im Bayern-Vergleich (compactwater gegen riverindex) enthielt der STRtree
nur die Grenzen jedes Flusses. Die Schnittprüfung lud vollständige Linien
bei Bedarf und hielt sie in einem FIFO-Cache mit 8 MiB GeoJSON-Budget.
Eine einzelne größere Linie durfte das Budget überschreiten.

Die RSS-Spitze bis zum fertigen Gewässerplan sank von 1.199,4 auf
1.168,6 MiB. Die Polygonprüfung dauerte jedoch 5,64 statt 2,56 Sekunden.
Die größte RSS-Stichprobe im Prozessbaum stieg von 1.336,2 auf 1.380,7 MiB,
die Finalisierung dauerte 142,25 statt 138,84 Sekunden. Alle Gewässerdateien
und Geometriebefunde stimmten überein. Unter 83.305 öffentlichen Dateien
änderten sich nur die beiden Build-Zeitstempel. Ein Laufpaar belegt keine
dauerhafte Verschlechterung, zeigt aber keinen Gesamtvorteil. Daher bleibt
der bisherige Index mit vollständigen Linien erhalten.

### Node-Metadaten vor der Gewässerplanung freigeben

Die isolierte Finalisierung verwirft nach der Mengenkontrolle Node-Tags,
deren Schlüsselreihenfolge und die ursprüngliche Reihenfolge der Nodes,
wenn sie den Datensatz exklusiv besitzt. Sie aktualisiert die Schätzung
des belegten Speicherbudgets. Koordinaten und Ways bleiben für den Katalog
erhalten. Der Gewässerexport braucht die ursprüngliche Tag-Reihenfolge
von Ways und Relationen. Ein Vorversuch ohne diese Angaben scheiterte
beim Schreiben der Gewässerdateien.

Im Bayern-Laufpaar compactwater und leannodes sank die größte RSS-Stichprobe
im Prozessbaum von 1.336,2 auf 1.305,9 MiB. Bis zum Ende der Gewässerphase
stieg die Prozessspitze von 1.202,9 auf 1.233,2 MiB, bis zum Ende der
Katalogphase sank sie von 1.257,2 auf 1.233,2 MiB. Die Finalisierung dauerte
144,40 statt 138,84 Sekunden. Ein einzelnes Laufpaar erlaubt keine sichere
Aussage zur Wiederholbarkeit. Alle 13.984 Gewässerdateien und Geometriebefunde
stimmten überein. Unter 83.305 öffentlichen Dateien unterschieden sich nur
die Build-Zeitstempel in Impressum und Statistik. Beide Läufe übernahmen
die zwei bekannten Flussfehler.

### Identische Tag-Sätze von Ways gemeinsam speichern

Beim direkten PBF-Import teilen Ways mit identischen Schlüssel-Wert-Paaren
eine unveränderliche Map. Eine Tabelle mit 16.384 schwachen Referenzen
prüft vor jeder Wiederverwendung den gesamten Inhalt. Kollisionen verdrängen
nur den Kandidaten. Der letzte Besitzer gibt die Map frei. Die ursprüngliche
Tag-Reihenfolge bleibt separat pro Way erhalten. Beim Zusammenführen mehrfach
vorkommender Ways wird eine gemeinsam genutzte Map vor Änderungen kopiert.
Die Schätzung für das Speicherbudget zählt die Tags weiterhin konservativ
pro Way. Das Snapshot-Format bleibt unverändert. Der Leser stellt die gemeinsame
Speicherung beim Einlesen jedes Ways wieder her.

Bayern, ein Laufpaar mit direktem PBF-Import und vorhandenen Flussmodellen.
Der Snapshot-Leser wurde separat per Rust-Test geprüft.

| Messwert | leannodes | sharedways |
| --- | ---: | ---: |
| RSS nach dem Import | 747,7 MiB | 492,2 MiB |
| RSS-Spitze bis Ende der Gewässerphase | 1.233,2 MiB | 1.002,4 MiB |
| RSS-Spitze bis Ende der Katalogphase | 1.233,2 MiB | 1.042,8 MiB |
| Größte RSS-Stichprobe im Prozessbaum | 1.305,9 MiB | 1.121,9 MiB |
| Gesamte Finalisierung | 144,40 s | 139,27 s |

Die 13.984 Gewässerdateien, Geometriebefunde und die Planschätzung von
851.528.672 Byte stimmten überein. Bei 83.305 öffentlichen Dateien änderten
sich nur die Build-Zeitstempel in Impressum und Statistik. Beide Läufe
übernahmen 16.040 erfolgreiche Flüsse und die zwei bekannten Fehler.

### Flussgeometrien für stehende Gewässer auf Datei auslagern

Der native Build schreibt pro Fluss einen GeoJSON-Eintrag in eine anonyme
temporäre Datei im Staging-Verzeichnis. Im Speicher verbleiben die ID,
der Offset und die Länge. Beim Aufbau des GEOS-Index und für die benötigten
Verbindungen liest der Build jeweils einen Eintrag. Der GEOS-Index enthält
weiterhin alle Linien. Nach der Gewässerveröffentlichung oder beim Abbruch
wird die Datei geschlossen und freigegeben. Der zusätzliche Platzbedarf
auf dem Datenträger entspricht der Summe der kodierten Geometrien.
Das bisherige Planbudget zählt die ausgelagerten Daten weiterhin vollständig.

Bayern, ein Laufpaar mit vorhandenen Flussmodellen und direktem PBF-Import.

| Messwert | sharedways | filegeo |
| --- | ---: | ---: |
| RSS-Spitze bis Ende der Gewässerplanung | 906,5 MiB | 867,1 MiB |
| RSS-Spitze bis Ende der Gewässerphase | 1.002,4 MiB | 945,0 MiB |
| RSS-Spitze bis Ende der Katalogphase | 1.042,8 MiB | 992,2 MiB |
| Größte RSS-Stichprobe im Prozessbaum | 1.121,9 MiB | 1.071,3 MiB |
| Gewässerphase | 17,65 s | 17,92 s |
| Gesamte Finalisierung | 139,27 s | 138,26 s |

Die 13.984 Gewässerdateien, Geometriebefunde und die Planschätzung von
851.528.672 Byte blieben gleich. Unter 83.305 öffentlichen Dateien änderten
sich nur die Build-Zeitstempel in Impressum und Statistik. Beide Läufe
übernahmen 16.040 erfolgreiche Flüsse und die zwei bekannten Fehler.

### Gewässermodelle und Index eintragsweise verarbeiten

Der native Build schreibt jedes fertige Gewässermodell mit den zugehörigen
GeoJSON-Daten in eine temporäre Datei und die Features für den Index in
eine zweite. Er zählt dabei die ursprünglichen JSON-Bytes für die bestehende
Budgetprüfung. Die Veröffentlichung liest pro Schritt einen Datensatz.
Der Index übernimmt die Features direkt aus der zweiten Datei. Beide Dateien
werden nach ihrer jeweiligen letzten Verwendung geschlossen. Die Verarbeitung
benötigt damit zusätzlichen temporären Plattenplatz. Der GEOS-Index und die
Gruppen der noch zu vereinigenden Polygone bleiben im Speicher.

Für Manifest und Katalog wird dieselbe Indexdatei zweimal durchlaufen.
Jeder Durchlauf überspringt die jeweils andere Liste und dekodiert nur einen
Eintrag gleichzeitig. Das externe Worker-Format bleibt unverändert.

Bayern, ein Laufpaar mit vorhandenen Flussmodellen und direktem PBF-Import.

| Messwert | filegeo | streammodels |
| --- | ---: | ---: |
| RSS-Spitze bis Ende der Gewässerplanung | 867,1 MiB | 793,2 MiB |
| RSS-Spitze bis Ende der Gewässerphase | 945,0 MiB | 876,0 MiB |
| RSS-Spitze bis Ende der Katalogphase | 992,2 MiB | 916,1 MiB |
| Größte RSS-Stichprobe im Prozessbaum | 1.071,3 MiB | 995,2 MiB |
| Gewässerphase | 17,92 s | 17,41 s |
| Gesamte Finalisierung | 138,26 s | 137,27 s |

Die Messung im Abstand von etwa 200 ms kann kurze Spitzen übersehen.
Die 13.984 Gewässerdateien, Geometriebefunde und die Planschätzung von
851.528.672 Byte blieben gleich. Unter 83.305 öffentlichen Dateien änderten
sich nur die Build-Zeitstempel in Impressum und Statistik. Beide Läufe
übernahmen 16.040 erfolgreiche Flüsse und die zwei bekannten Fehler.

## Vollständiger Bayern-Build nach der Umstellung auf Einzelverarbeitung

Auf megatherium lief streambayern-4 mit denselben Einstellungen wie
allbayern-4 in einem neuen Ausgabeverzeichnis. Beide Vollbuilds nutzten
die gemeinsame PBF-Vorfilterung, das Regionalarchiv für die Finalisierung,
Metro-Layout, einen Worker, Vierergruppen und 3072 MiB Cachebudget.

| Höchste beobachtete RSS-Summe im Prozessbaum | allbayern-4 | streambayern-4 |
| --- | ---: | ---: |
| Flächenprozess aktiv | 358,4 MiB | 357,4 MiB |
| Regionalprozess aktiv | 1.093,0 MiB | 828,9 MiB |
| Flussgruppenprozess aktiv | 1.316,0 MiB | 1.374,2 MiB |
| Katalogprozess aktiv | 1.543,8 MiB | 974,3 MiB |
| Gesamter Lauf | 1.543,8 MiB | 1.374,2 MiB |

Die Gesamtlaufzeit ab Shell-Aufruf lag bei 17 min 36 s gegenüber 17 min
39 s. Die höchste Stichprobe sank um 169,6 MiB (11,0 %). Die Zuordnung
erfolgt anhand der Prozess-IDs im Build-Protokoll. Die Stichproben im
Abstand von etwa 200 ms können kurze Spitzen übersehen und gemeinsame
Speicherseiten mehrfach zählen. Ein Laufpaar erlaubt keine Aussage zur
Streuung oder zum Beitrag einzelner Änderungen.

Nach 152,25 s entfielen 938,3 MiB auf die Gruppe Q1653, Q1658711,
Q1658780 und Q166301 und 418,6 MiB auf den übergeordneten Modellprozess.
Bei der Donau (Q1653) stieg die RSS im Gruppenprozess von rund 106 auf
446 MiB beim Modellstart und von 446 auf 662 MiB bei passage_input.
Nach Freigabe des Donau-Datensatzes lag sie noch bei 906 MiB. Die Gruppe
erreichte ihre Spitze später bei der Amper. Für die nächste Messung
empfiehlt sich ein Vergleich dieser Gruppe mit einzeln verarbeiteten Flüssen.

16.040 Flüsse und 4.661 stehende Gewässer wurden veröffentlicht. Bei
Q130376240 und Q1644 fehlten erneut Kanten des Hauptflusses. Status,
strukturelle QA und die Prüfsummen aller 48.120 Flussdateien und 13.984
Gewässerdateien stimmten überein. Unter 83.305 öffentlichen Dateien
änderten sich nur die Build-Zeitstempel in Impressum und Statistik.
Alle Zähler in retained_after standen auf null.

## Direkte Übergabe bei Modellstart und Passagen

Der native Modellstart übergibt die Daten für die Endpunktprüfung als
Rust-Strukturen an die bestehende Berechnung. Im Batch entfällt nach der
Prüfung das Zwischenergebnis der Hauptlaufauswahl. Positionen und Ereignisse
wechseln ohne vollständige Kopie in den Modellzustand. Für Haupt- und
Nebenläufe erhält die Passagenberechnung typisierte Koordinaten, Wege und
Relationen. Die JSON-Schnittstellen für externe Aufrufe bleiben erhalten.

Vier gezielt ausgewählte Flüsse aus der Bayern-PBF (Q1653, Q1658711,
Q1658780, Q166301), jeweils ein Worker, ein neuer Ausgabeordner pro Lauf.
Gruppengröße 1 startet für jeden Fluss einen eigenen Prozess.

| Messwert in MiB | Vorher | Nachher |
| --- | ---: | ---: |
| Prozessbaum, Vierergruppe | 1.194,2 | 928,9 |
| Gruppenprozess, Vierergruppe | 937,3 | 671,6 |
| Prozessbaum, Einzelverarbeitung | 882,0 | 899,8 |
| Einzelprozess Donau | 758,2 | 681,6 |
| Einzelprozess Amper | 394,6 | 274,6 |

Die vier Läufe stimmten bei der strukturellen QA und allen 12 Flussdateien
sowie 22 Gewässerdateien überein. Unter 541 öffentlichen Dateien wichen
nur die zwei Build-Zeitstempel ab. Die Prozessbaumwerte sind Stichproben
und die Einzelprozesswerte vom Betriebssystem gemeldete Spitzen. Während
eines Teils des ersten Einzellaufs lief außerhalb des gemessenen Prozessbaums
der Release-Build. Aus diesen Läufen wird kein Laufzeitvorteil abgeleitet.
Die Gruppengröße bleibt unverändert.

### Vollbuild mit direkter Datenübergabe

Im vollständigen Bayern-Vergleich (streambayern-4 gegen typedbayern-4)
sank die höchste RSS-Stichprobe im Prozessbaum von 1.374,2 auf 1.199,0 MiB
(12,7 %). Beide Läufe verwendeten Vierergruppen. Die Laufzeit betrug
17 min 36 s und 17 min 33 s. Während des Katalogprozesses stieg die größte
Stichprobe von 974,3 auf 997,1 MiB. Ein Laufpaar mit etwa 200 ms
Abtastintervall erlaubt keine Aussage zur Streuung.

Die Gesamtspitze lag erneut bei der Donau-Amper-Gruppe. Die Vorbereitung
der Passagen für die Donau erhöhte die RSS des Gruppenprozesses um
2,4 MiB statt rund 216 MiB. Beim Modellstart stieg sie von 106,6 auf
437,3 MiB. Nach der Donau blieb sie bei 601,9 MiB. Diese RSS-Werte
unterscheiden nicht zwischen noch verwendeten Daten und vom Allocator
für spätere Verwendung zurückgehaltenem Speicher.

Alle 48.120 Flussdateien und 13.984 Gewässerdateien waren bytegleich.
Unter den 83.305 öffentlichen Dateien unterschieden sich nur die
Build-Zeitstempel in Impressum und Statistik. Status und strukturelle QA
stimmten überein, einschließlich der zwei bekannten Fehler Q130376240
und Q1644. Alle Zähler in retained_after standen auf null.

## Graphenaufbau und Hauptlaufauswahl

Der Graph speichert die Herkunft einer Kante als sortierte Liste eindeutiger
Way-IDs. Die Hilfsindizes für die Hauptlaufreparatur werden vor dem Aufbau
der Kanten freigegeben. Die Pfadauswahl übernimmt die Komponenten und gibt
den bereits vorbereiteten ausgewählten Graphen mit dem Pfad zurück.
Modellstart und Kanalorientierung verwenden die typisierte Nachbarschaft.
Die externen JSON-Operationen liefern weiterhin das bisherige Format.

Bei der Auswahl der vier Flüsse um Donau und Amper sank die größte
Prozessbaum-Stichprobe von 928,9 auf 911,1 MiB. Die vom Betriebssystem
gemeldete Spitze des Gruppenprozesses stieg von 671,6 auf 683,5 MiB.
Alle 12 Flussdateien und 22 Gewässerdateien blieben gleich. Unter den
541 öffentlichen Dateien wichen nur die beiden Build-Zeitstempel ab.

Die neuen Messpunkte im vollständigen Bayern-Lauf zeigen für die Donau
folgende RSS-Werte im Gruppenprozess.

| Messpunkt | MiB |
| --- | ---: |
| Vor Modellstart | 106,7 |
| Graph aufgebaut | 146,4 |
| Hauptlauf ausgewählt | 157,4 |
| Vor Aufbau des JSON-Modellzustands | 199,9 |
| Modellzustand gespeichert | 423,4 |
| Nach Freigabe des Donau-Datensatzes | 538,5 |

Die Messpunkte geben den jeweiligen residenten Speicher an. Ihre Differenz
ist keine Zuordnung zu einzelnen Allokationen. Der größte Anstieg zwischen
den Messpunkten beim Start liegt beim Aufbau und Speichern des Modellzustands.

Im vollständigen Vergleich von typedbayern-4 mit graphlitebayern-4 sank
die höchste Prozessbaum-Stichprobe von 1.199,0 auf 1.168,4 MiB (2,6 %).
Die Laufzeit betrug 17 min 33 s und 17 min 23 s. Während des Regionalprozesses
stieg der Wert von 749,0 auf 872,8 MiB, während des Katalogprozesses sank
er von 997,1 auf 982,2 MiB. Das einzelne Laufpaar mit etwa 200 ms
Abtastintervall erlaubt keine sichere Aussage zur Streuung.

Alle 48.120 Flussdateien und 13.984 Gewässerdateien hatten identische
Prüfsummen. Unter 83.305 öffentlichen Dateien änderten sich nur die
Build-Zeitstempel in Impressum und Statistik. Status und strukturelle QA
stimmten inklusive der bekannten Fehler Q130376240 und Q1644 überein.
Alle Zähler in retained_after standen auf null.

## Typisierter Graph im nativen Modellprozess

Der native Build hält den Graphen als Rust-Struktur bis zum Abschluss
des Flussmodells. Kanten und Richtungsdaten entfallen im JSON-Modellzustand.
Für die verbleibenden Verarbeitungsschritte und die Qualitätsprüfung bleiben
Hauptweg-IDs, Herkunft, Hauptkanten und gegebenenfalls Reparaturangaben
erhalten. Die Kanalorientierung kann eine veränderbare Kopie des typisierten
Graphen benötigen. Die Budgetprüfung zählt die vollständige JSON-Größe
über einen Zähler, ohne dafür einen JSON-Baum anzulegen. Nach der Berechnung
übergibt der Gruppenprozess nur das fertige Modell. Die externen
Worker-Operationen mit Graphausgabe behalten ihr bisheriges Format.

Die Vierergruppe mit Donau und Amper (graphlite4 gegen typedgraph4)
erreichte im Gruppenprozess 444,4 statt 683,5 MiB. Während der
Gruppenberechnung sank die höchste RSS-Stichprobe im gesamten Prozessbaum
von 911,1 auf 701,8 MiB, im gesamten Testlauf von 911,1 auf 794,5 MiB.
Alle 12 Flussdateien und 22 Gewässerdateien blieben gleich. Unter 541
öffentlichen Dateien änderten sich nur die beiden Build-Zeitstempel.

### Vollständiger Bayern-Build mit typisiertem Graphen

Beide Läufe nutzten auf megatherium einen Worker, Vierergruppen, Metro-Layout,
3072 MiB Cachebudget und eine neue Ausgabe für alle 16.042 Flussziele.

| Messwert | graphlitebayern-4 | typedgraphbayern-4 |
| --- | ---: | ---: |
| RSS-Summe bei aktivem Regionalprozess | 872,8 MiB | 877,4 MiB |
| RSS-Summe bei aktivem Flussgruppenprozess | 1.168,4 MiB | 794,8 MiB |
| RSS-Summe bei aktivem Katalogprozess | 982,2 MiB | 933,2 MiB |
| Höchste Stichprobe im gesamten Prozessbaum | 1.168,4 MiB | 933,2 MiB |
| Laufzeit ab Shell-Aufruf | 17 min 23 s | 15 min 57 s |

Die höchste beobachtete RSS-Summe sank um 235,1 MiB (20,1 %). Sie lag
beim Katalogprozess. Die Messung im Abstand von etwa 200 ms kann kurze
Spitzen übersehen und geteilte Seiten mehrfach zählen. Ein Laufpaar belegt
keine feste Speicherobergrenze. Bei der Donau stieg die RSS beim Speichern
des Modellzustands von 200,5 auf 200,7 MiB. Nach Abschluss des Modells
lag sie bei 317,2 statt 538,5 MiB.

Status und strukturelle QA stimmten überein. Bei 16.040 erfolgreichen
Flüssen und 4.661 stehenden Gewässern blieben alle 48.120 Flussdateien
und 13.984 Gewässerdateien bytegleich. Bei 83.305 öffentlichen Dateien
änderten sich nur die Build-Zeitstempel in Impressum und Statistik.
Für Q130376240 und Q1644 fehlten weiterhin Kanten des Hauptflusses.
Alle Zähler in retained_after standen auf null.

### Bayern-Build mit früherer Speicherfreigabe und gruppierter Wegsuche

Die strukturelle Prüfung nutzt den vorhandenen Knotenindex. Die Suche
nach zusammenhängenden Wegen baut ihren Hilfsindex jeweils für einen
normalisierten Namen auf und gibt ihn danach frei. Der regionale Ausschnitt
nutzt dieselbe Suche. Nach dem Schreiben des Archivs kann die globale
Knotenreihenfolge entfallen.

Beim isolierten Build mit Website und stehenden Gewässern schreibt der
Prozess die für den Katalog benötigten Flussdaten in eine temporäre Datei.
So kann er die Region nach der Gewässerplanung freigeben. Der Katalog liest
die Einträge später einzeln. Dafür wird vorübergehend Plattenplatz benötigt.
Die Veröffentlichung übernimmt nur die benötigten IDs und vermeidet Kopien
der Dateimetadaten.

Die drei Vollbuilds nutzten dieselben Einstellungen wie im vorigen Abschnitt.
Der Zwischenstand leanstage enthielt bereits die Änderungen am Katalog.
Mit portgroups kam die gruppierte Suche auch im regionalen Ausschnitt zum
Einsatz und die globale Knotenreihenfolge wurde früher freigegeben.

| Höchste RSS-Summe im Prozessbaum | typedgraph | leanstage | portgroups |
| --- | ---: | ---: | ---: |
| Regionalprozess aktiv | 877,4 MiB | 838,6 MiB | 797,5 MiB |
| Flussgruppenprozess aktiv | 794,8 MiB | 793,1 MiB | 772,0 MiB |
| Katalogprozess aktiv | 933,2 MiB | 709,3 MiB | 759,1 MiB |
| Abschluss ohne Katalogprozess | 718,5 MiB | 728,6 MiB | 769,4 MiB |
| Gesamtlauf | 933,2 MiB | 838,6 MiB | 797,5 MiB |

Die höchste Stichprobe sank von typedgraph zu portgroups um 135,7 MiB
(14,5 %). Die Laufzeit betrug 15 min 57 s bzw. 15 min 53 s. Die Messung
alle rund 200 ms kann kurze Spitzen übersehen und gemeinsam genutzte Seiten
mehrfach zählen. Die 797,5 MiB sind daher keine garantierte Obergrenze.

Die strukturelle QA und alle Flussstatus blieben gleich. Für Q130376240
und Q1644 fehlten weiterhin Hauptflusskanten. Die Prüfsummen aller 48.120
Flussdateien und 13.984 Gewässerdateien stimmten überein. Unter 83.305
öffentlichen Dateien änderten sich nur die Zeitstempel in Impressum und
Statistik. Alle Zähler in retained_after standen am Ende auf null.

### Kompakter Knoten-Weg-Index

Der regionale Prozess sortiert die Paare zunächst in voller Breite und
legt die Reihenfolge an Kreuzungen anhand der ursprünglichen Weg-IDs fest.
Danach überschreibt er die bereits gelesenen Paare in derselben Datei.
Ein 64-Bit-Wort enthält den Abstand zur kleinsten Knoten-ID und die Position
in einer sortierten Liste aller Weg-IDs. Reichen die Bits für beide Werte
zusammen nicht aus, bleibt das bisherige Format erhalten.

Für Bayern benötigen die 4.673.063 eindeutigen Paare mit der Wegliste
40.913.800 statt 76.593.840 Byte (39,0 statt 73,0 MiB). Beim Sortieren
wird weiterhin die ungekürzte Datei benötigt. Der Vorteil entsteht beim
anschließenden Aufbau des Archivs. Die Archivierung dauerte im Lauf
portgroups 25,79 s und im Lauf packedid 25,45 s.

| Höchste RSS-Summe im Prozessbaum | portgroups | packedid |
| --- | ---: | ---: |
| Regionalprozess aktiv | 797,5 MiB | 764,5 MiB |
| Flussgruppenprozess aktiv | 772,0 MiB | 723,1 MiB |
| Katalogprozess aktiv | 759,1 MiB | 722,7 MiB |
| Abschluss ohne Katalogprozess | 769,4 MiB | 727,5 MiB |
| Gesamtlauf | 797,5 MiB | 764,5 MiB |
| Laufzeit ab Shell-Aufruf | 15 min 53 s | 16 min 02 s |

Die Spitze sank um 33,1 MiB (4,1 %). Der Index existiert nur in der
Regionalphase. Unterschiede in späteren Phasen können daher auch von der
Speicherverwaltung des Betriebssystems abhängen. Während eines Teils der
Flussberechnung liefen separat Python-Tests. Die RSS-Summe umfasst nur
den Build-Prozessbaum. Die Stichproben im Abstand von rund 200 ms können
kurze Spitzen übersehen und geteilte Seiten mehrfach zählen.

Alle 48.120 Flussdateien und 13.984 Gewässerdateien blieben bytegleich.
Unter den 83.305 öffentlichen Dateien änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturelle QA und Status blieben gleich, auch
die fehlenden Hauptflusskanten bei Q130376240 und Q1644. Alle Zähler in
retained_after standen auf null.

### Kompakte OSM-Tags und Freigabe der Archivseiten

Identische Tagsätze von Wegen teilen sich bereits beim Import und beim
Lesen des Snapshots einen Speicherbereich. Der Lauf flattag speichert
die Schlüssel und Werte von Knoten, Wegen und Relationen als sortierte
Paare in einem zusammenhängenden Array. Beim Einlesen mehrfach gesetzter
Schlüssel gilt weiterhin der letzte Wert. Die JSON-Darstellung und die
separat erfasste ursprüngliche Reihenfolge der PBF-Schlüssel bleiben
erhalten. Die Schätzung für das Cachebudget blieb unverändert.

Direkt nach dem Import sank die RSS des Regionalprozesses von 439,6 auf
374,8 MiB. Bei der Flussberechnung erreichte der Prozessbaum trotzdem
776,8 MiB in der Vierergruppe mit der Donau. Dabei entfielen 323,1 MiB
auf den koordinierenden Prozess und 407,3 MiB auf den Flussprozess.

Im Lauf remap sollte der koordinierende Prozess nach der Übergabe von
mindestens 16.384 Knoten pro Gruppe die Speicherabbildungen der beiden
Tabellen für Koordinaten und gemeinsame Archivdatensätze ersetzen.
Eine zweite Referenz der Prüfsummenberechnung verhinderte dies im
Vollbuild. Die gemessenen 666,1 MiB belegen daher keine Wirkung der
Freigabe. Die Korrektur folgt im Lauf ownsite. Nachfolgende
Zugriffe laden die Seiten bei Bedarf. Der Schwellenwert ist eine Heuristik,
damit kleine Gruppen weiter auf bereits geladene Seiten zugreifen können.
Das betrifft nur die Kombination aus isolierter Regionalvorbereitung
und isolierter Flussberechnung.

| Höchste RSS-Summe im Prozessbaum | packedid | flattag | remap |
| --- | ---: | ---: | ---: |
| Regionalprozess aktiv | 764,5 MiB | 607,6 MiB | 697,1 MiB |
| Flussgruppenprozess aktiv | 723,1 MiB | 776,8 MiB | 666,1 MiB |
| Katalogprozess aktiv | 722,7 MiB | 670,1 MiB | 658,8 MiB |
| Abschluss ohne Katalogprozess | 727,5 MiB | 745,5 MiB | 737,1 MiB |
| Gesamtlauf | 764,5 MiB | 776,8 MiB | 737,1 MiB |
| Laufzeit ab Shell-Aufruf | 16 min 02 s | 16 min 06 s | 16 min 03 s |

Bei der Donau-Gruppe belegte der Koordinator in der höchsten Stichprobe
von remap 237,8 MiB. Die Gesamtspitze lag nun beim Abschluss der Website.
Sie sank gegenüber packedid um 27,3 MiB (3,6 %). Die Regionalphase
schwankte bereits vor der Verarbeitung der Flussgruppen.
Während flattag liefen zeitweise Rust-Tests außerhalb des Prozessbaums.
Die Unterschiede lassen sich daher nur teilweise den Änderungen zuordnen.
Stichproben alle rund 200 ms können kurze Spitzen übersehen und gemeinsam
genutzte Seiten mehrfach erfassen.

Bei beiden Vergleichen waren alle 48.120 Flussdateien und 13.984
Gewässerdateien bytegleich. Bei 83.305 öffentlichen Dateien änderten
sich nur die Zeitstempel in Impressum und Statistik. Strukturelle QA
und Status blieben gleich. Bei Q130376240 und Q1644 fehlten weiterhin
Hauptflusskanten. Alle Zähler in retained_after standen am Ende auf null.

### Katalog für Kartenkacheln stückweise lesen

Der Lauf streamsite übergibt die bereits berechneten Kataloggrenzen an
die Kachelerstellung. Der JSON-Leser reicht jedes GeoJSON-Objekt einzeln
an die bestehende Geometrieverarbeitung weiter. Er prüft die Dateigröße,
das Array und das Ende der Eingabe. Die Website übernimmt die Liste der
Dateiprüfsummen direkt in den Veröffentlichungsbericht. Sie schreibt die
Zustandsdatei gepuffert und verschiebt anschließend das Ergebnis in den
Abschlussbericht. Die Prüfung vorhandener Ausgaben vermeidet ebenfalls
Kopien der Dateilisten.

Für ownsite wird die Quelle zur Berechnung der Flussprüfsummen nur
angelegt, wenn die Prüfsummen noch berechnet werden müssen. Damit bleibt
im Archivbetrieb der Koordinator alleiniger Besitzer des Regionaldatensatzes.
Der Messpunkt `archive_pages_released` wird erst nach dem Austausch
beider Speicherabbildungen erfasst.

| Höchste RSS-Summe im Prozessbaum | remap | streamsite | ownsite |
| --- | ---: | ---: | ---: |
| Regionalprozess aktiv | 697,1 MiB | 699,4 MiB | 634,0 MiB |
| Flussgruppenprozess aktiv | 666,1 MiB | 786,3 MiB | 647,4 MiB |
| Katalogprozess aktiv | 658,8 MiB | 681,3 MiB | 683,3 MiB |
| Abschluss ohne Katalogprozess | 737,1 MiB | 297,7 MiB | 315,3 MiB |
| Gesamtlauf | 737,1 MiB | 786,3 MiB | 683,3 MiB |
| Laufzeit ab Shell-Aufruf | 16 min 03 s | 16 min 10 s | 15 min 57 s |

Auf megatherium liefen alle drei Vollbuilds mit einem Worker, Vierergruppen,
Metro-Layout und 3072 MiB Cachebudget. Bei ownsite wurden die Abbildungen
618-mal ersetzt. In der höchsten Stichprobe der Donau-Gruppe belegte der
Koordinator 191,5 MiB gegenüber 322,7 MiB bei streamsite. Die Gesamtspitze
lag nun beim Katalogprozess. Gegenüber remap sank sie um 53,8 MiB (7,3 %).
Die Stichproben alle rund 200 ms können kurze Spitzen übersehen und
geteilte Seiten mehrfach erfassen. Die Streuung zwischen den Läufen erlaubt
keine Garantie für eine feste Obergrenze.

Beide neuen Läufe stimmten bei der strukturellen QA und den Flussstatus
mit remap überein. Alle 48.120 Flussdateien und 13.984 Gewässerdateien
blieben bytegleich. Bei den 83.305 öffentlichen Dateien änderten sich
nur die Build-Zeitstempel in Impressum und Statistik. Q130376240 und
Q1644 fehlten weiterhin Hauptflusskanten. Am Ende von ownsite standen
alle Zähler in retained_after auf null.

### Gewässerplanung und Übergabe archivierter Flussdaten

Im Lauf leanwater verwendet die Gewässerplanung die Knotenlisten und Tags
der bereits importierten Wege. Sie wandelt Tags einzelner Kandidaten bei
Bedarf in JSON um und gibt den räumlichen Index vor der Berechnung von
Flächen und Umfängen frei. Der native Gewässerexport verwendet die festen
Pfade der Flussdateien. Er spart den zusätzlichen Katalog und die Liste
der Diagrammdaten ein, da die Website bereits die zwischengespeicherten
Objekte liest. Der eigenständige Export liefert beide weiterhin.

Für die globale Cache-Prüfsumme schreibt der Regionalprozess die sortierten
Wegverknüpfungen direkt in die Hashberechnung. Der Koordinator reicht
archivierte Wege und Relationen im vorhandenen JSON-Format weiter. Er
liest die Koordinaten einzeln beim Schreiben der Gruppeneingabe. Die
Reihenfolge der IDs und der Tags bleibt erhalten.

Im Lauf spoolwater stehen die verknüpften Weg-IDs hinter der jeweiligen
Auswahl in der temporären Archivdatei. Pro ID fallen dort acht Byte an.
Nur für eingeplante Flüsse werden die IDs gelesen. Die Gewässerplanung
indexiert die aus den Flusssegmenten berechneten Begrenzungen. Sie lädt
die vollständige Geometrie erst für mögliche Schnittpunkte nach. Der
Zwischenspeicher verdrängt die zuerst geladenen Linien zuerst. Die
8 MiB beziehen sich auf die Größe der serialisierten Geometrien. Eine
einzelne größere Linie darf das Budget bis zum nächsten Nachladen
überschreiten. Der Speicherbedarf der GEOS-Objekte kann davon abweichen.

| Höchste RSS-Summe im Prozessbaum | ownsite | leanwater | spoolwater |
| --- | ---: | ---: | ---: |
| Regionalprozess aktiv | 634,0 MiB | 619,5 MiB | 553,1 MiB |
| Flussgruppenprozess aktiv | 647,4 MiB | 574,1 MiB | 567,7 MiB |
| Katalogprozess aktiv | 683,3 MiB | 591,1 MiB | 560,7 MiB |
| Abschluss ohne Katalogprozess | 315,3 MiB | 306,2 MiB | 301,6 MiB |
| Gesamtlauf | 683,3 MiB | 619,5 MiB | 567,7 MiB |
| Laufzeit ab Shell-Aufruf | 15 min 57 s | 15 min 57 s | 16 min 02 s |

Alle drei Bayern-Builds liefen auf megatherium mit einem Worker,
Vierergruppen, Metro-Layout und 3072 MiB Cachebudget. Gegenüber ownsite
sank die höchste Stichprobe um 115,7 MiB (16,9 %). Sie lag bei der
Donau-Gruppe. Der geschätzte Archivindex sank von 25.643.832 auf
3.749.144 Byte, die temporäre Datei wuchs um 2.529.216 Byte.
Das Nachladen der Geometrien verschob Arbeit in die Polygonprüfung.
Diese dauerte bei spoolwater 6,16 s gegenüber 2,60 s bei leanwater.
Während leanwater liefen zeitweise Rust-Tests außerhalb des Prozessbaums.
Die Stichproben alle rund 200 ms können kurze Spitzen übersehen und
geteilte Seiten mehrfach erfassen. Sie belegen keine feste Obergrenze.

Die strukturelle QA und alle Flussstatus stimmen mit ownsite überein.
Bei 16.040 erfolgreichen Flüssen und 4.661 stehenden Gewässern blieben
48.120 Flussdateien und 13.984 Gewässerdateien bytegleich. Bei 83.305
öffentlichen Dateien änderten sich nur die Zeitstempel in Impressum und
Statistik. Q130376240 und Q1644 fehlten weiterhin Hauptflusskanten.
Alle Zähler in retained_after standen bei spoolwater auf null.

### Gemeinsame Koordinatentabelle für Flussmodelle

Im Lauf sharednodes greifen Endpunkt-, Transfer- und Seitenarmberechnung
auf die Knotentabelle des jeweiligen Modells zu. Eigenständige Aufrufe
und explizite Teilmengen behalten ihre eigene Tabelle. Doppelte IDs und
nicht endliche Koordinaten werden weiterhin geprüft. Der native Build
gibt den Seitenarmgraphen nach der Ermittlung der geordneten Kanten frei.

| Höchste RSS-Summe im Prozessbaum | spoolwater | sharednodes |
| --- | ---: | ---: |
| Regionalprozess aktiv | 553,1 MiB | 544,5 MiB |
| Flussgruppenprozess aktiv | 567,7 MiB | 503,4 MiB |
| Katalogprozess aktiv | 560,7 MiB | 548,6 MiB |
| Abschluss ohne Katalogprozess | 301,6 MiB | 290,4 MiB |
| Gesamtlauf | 567,7 MiB | 548,6 MiB |
| Laufzeit ab Shell-Aufruf | 16 min 02 s | 15 min 49 s |

Beide Bayern-Läufe nutzten auf megatherium einen Worker und Vierergruppen.
Bei der Donau blieb die RSS zwischen side_metadata_ready und side_nodes_ready
bei 300,2 MiB. Zuvor stieg sie um rund 45 MiB. Die Änderungen betreffen die
Flussberechnung. Die Schwankungen der übrigen Phasen lassen sich daraus
nicht ableiten. Die Stichproben alle rund 200 ms können kurze Spitzen
übersehen und geteilte Seiten mehrfach erfassen.

Alle 48.120 Flussdateien und 13.984 Gewässerdateien blieben bytegleich.
Unter den 83.305 öffentlichen Dateien änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturelle QA und Status blieben gleich. Bei
Q130376240 und Q1644 fehlten weiterhin Hauptflusskanten. Alle Zähler in
retained_after standen auf null.

### Kompakte Koordinaten und Prüfsummen der Veröffentlichung

Für coordpack speichert der Regional- und Katalogprozess die Koordinaten
als ganzzahlige Zehnmillionstel Grad und die IDs als Abstand zum Blockanfang.
Nur bei bitgenauer Rückrechnung aller Werte wird die ursprüngliche
Dateiabbildung ersetzt. Beim Umwandeln liegen beide Tabellen kurzzeitig
gleichzeitig im Speicher. Der geschätzte Platzbedarf sinkt für Bayern um
49,7 MiB. Das private Archivformat bleibt gleich. Bei coordsig verarbeitet
die Prüfsummenberechnung die Dateilisten direkt und die Übergabe der
Flussdaten an den Katalogprozess schreibt gepuffert.

| Höchste RSS-Summe im Prozessbaum | sharednodes | coordpack | coordsig |
| --- | ---: | ---: | ---: |
| Regionalprozess aktiv | 544,5 MiB | 542,2 MiB | 554,7 MiB |
| Flussgruppenprozess aktiv | 503,4 MiB | 497,7 MiB | 510,7 MiB |
| Katalogprozess aktiv | 548,6 MiB | 556,3 MiB | 530,3 MiB |
| Gesamtlauf | 548,6 MiB | 556,3 MiB | 554,7 MiB |
| Laufzeit ab Shell-Aufruf | 15 min 49 s | 15 min 52 s | 15 min 53 s |

Die beiden Bayern-Vollbuilds mit einem Worker und Vierergruppen zeigen
keine Senkung der Gesamtspitze. Die Stichproben alle rund 200 ms können
kurze Spitzen übersehen und geteilte Seiten mehrfach erfassen.

Alle 48.120 Flussdateien und 13.984 Gewässerdateien blieben bytegleich.
Unter den 83.305 öffentlichen Dateien änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturelle QA und Status blieben gleich. Bei
Q130376240 und Q1644 fehlten weiterhin Hauptflusskanten. Alle Zähler in
retained_after standen bei coordsig auf null.

### Bayern – Regionalarchiv isoliert

Release-Binary mit `--native-build-stage region`, direkter Bayern-PBF,
automatischer Auswahl, einem Worker und Vierergruppen. Für die Messung
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` und auf macOS
`FLUSSDIAGRAMME_TRACE_HEAP=1` setzen. Die Messpunkte erfassen den
Regionalprozess allein. Die 16.042 Ziele, 330.576 Wege und 3.553 Relationen
im Archiv sowie die 569.451.256 Archivbytes stimmen mit coordsig überein.

| Zeitpunkt | RSS in MiB | Genutzter Heap in MiB |
| --- | ---: | ---: |
| Vor der ersten Auswahl | 415,4 | 314,0 |
| Nach 1.000 Zielen | 492,9 | 322,8 |
| Nach 2.000 Zielen | 499,0 | 323,1 |
| Nach 16.000 Zielen | 501,1 | 341,2 |
| Nach Freigabe der Positionstabellen und des Schreibpuffers für Datensätze | 501,1 | 317,3 |
| Nach Freigabe des Regionalindex | 335,3 | 228,2 |
| Nach Freigabe der Wege, Relationen und Reihenfolge | 331,7 | 87,3 |

Die Prozessspitze lag bei 501,2 MiB. Bereits die ersten 1.000 Ziele
erhöhten den RSS um 77,5 MiB bei nur 8,8 MiB zusätzlichem genutztem Heap.
Die Messpunkte unterscheiden eingelesene Dateiseiten und wiederverwendete
Heap-Seiten nicht. Der Rückgang beim Freigeben des Index um 165,8 MiB
ist keine Prognose für die mögliche Einsparung während der Auswahl.
Als Nächstes die residenten Seiten der Knotenzuordnung und die temporären
Allokationen der ersten 1.000 Auswahlen getrennt messen.

### Bayern – Diagonalen im GEOS-Regionalindex

Für Wasserflächen, Brücken, Wasserrelationen und Bauwerke genügt bei der
STRtree-Abfrage die Bounding Box. Eine Linie zwischen gegenüberliegenden
Ecken hat dieselben Grenzen wie der bisherige geschlossene Ring. Das gilt
für Einträge und Suchfenster. Die Originalgeometrien bleiben unverändert.

Isolierte Regionalphase wie oben, mit Diagonalen 479,1 MiB RSS-Spitze
gegenüber 501,2 MiB im früheren Lauf und 492,5 MiB im Kontrolllauf mit
paralleler Kompilierung. Der genutzte Heap vor der ersten Auswahl sank
von 314,0 auf 288,9 MiB und nach 16.000 Zielen von 341,2 auf 316,2 MiB.
Der frühe RSS-Anstieg bleibt bestehen. Kein neuer Gesamtbuild.

Alle 674.667.808 Bytes vor dem Archivverzeichnis sind bytegleich.
Das dekodierte Verzeichnis stimmt bis auf drei Laufzeiten und die vom
Programmhash abhängigen Cache-Signaturen überein. Alle drei Offsets im
Dateiende sind gleich.

### Bayern – Vollbuild mit GEOS-Diagonalen (diagfull)

Ein Worker, Vierergruppen, RSS-Summe im Prozessbaum etwa alle 200 ms.
Geteilte Seiten können mehrfach gezählt und kurze Spitzen verpasst werden.

| Phase | coordsig | diagfull |
| --- | ---: | ---: |
| Regionalprozess aktiv | 554,7 MiB | 530,6 MiB |
| Flussgruppenprozess aktiv | 510,7 MiB | 504,9 MiB |
| Katalogprozess aktiv | 530,3 MiB | 538,3 MiB |
| Gesamtspitze | 554,7 MiB | 538,3 MiB |
| Laufzeit | 15 min 53 s | 15 min 54 s |

Der Regionalprozess allein meldete 478,0 MiB Spitze. Zwei vmmap-Aufnahmen
bei Beginn der Auswahl und nach rund 1.000 Zielen zeigen durchgehend
35,7 MiB residente Dateiseiten. Die residenten Seiten in Malloc Large
(empty) stiegen von 42,1 auf 103,8 MiB, die aktiven Allokationen laut
Malloc-Zonen von 291,6 auf 299,6 MiB. Damit erklärt der vom Allocator
zurückgehaltene Speicher einen Großteil des frühen Anstiegs. Die konkreten
temporären Allokationen sind noch offen. Einzelmessungen erlauben keine
Aussage zur Streuung. Die höchste Summe liegt nun beim Katalogaufbau.

Alle Prüfsummen für 48.120 Fluss- und 13.984 Gewässerdateien stimmen
überein. Unter 83.305 öffentlichen Dateien weichen nur die Zeitstempel in
Impressum und Statistik ab. Strukturelle QA und Status sind unverändert.
Q130376240 und Q1644 fehlen weiterhin Hauptflusskanten.

### Bayern – kompakte Katalogübergabe (catcompact)

Der Elternprozess schreibt die nach ID sortierten Dateilisten erfolgreicher
Flüsse. Der Katalogprozess liest die Listen als unveränderte JSON-Fragmente
für beide Signaturen. Der neue Test catalogue_handoff_preserves_signature_bytes
prüft die Bytefolge und den Ausschluss fehlgeschlagener Flüsse.

| RSS-Summe im Prozessbaum, ein Worker, Vierergruppen | diagfull | catcompact |
| --- | ---: | ---: |
| Regionalprozess aktiv | 530,6 MiB | 528,0 MiB |
| Flussgruppenprozess aktiv | 504,9 MiB | 528,1 MiB |
| Katalogprozess aktiv | 538,3 MiB | 487,4 MiB |
| Gesamtspitze | 538,3 MiB | 528,1 MiB |
| Laufzeit | 15 min 54 s | 15 min 49 s |

Der Katalogprozess allein startete den Import bei 14,4 statt 55,2 MiB.
Im separaten Replay mit erneutem PBF-Import waren es 14,2 statt 55,2 MiB
und 523,4 statt 527,3 MiB Prozessspitze. Der Referenz-Replay überlappte
mit Kompilierung und Tests. Die Spitzen sind Einzelmessungen. Die
Flussgruppenspitze bei 135,23 s liegt vor der geänderten Katalogübergabe.

In beiden Vergleichen waren alle 48.120 Fluss- und 13.984 Gewässerdateien
laut Prüfsummen identisch. Bei den 83.305 öffentlichen Dateien änderten
sich nur die Zeitstempel in Impressum und Statistik. Strukturelle QA im
Vollbuild und Status blieben gleich. Q130376240 und Q1644 fehlen weiterhin
Hauptflusskanten. Deshalb meldet die direkte Replay-CLI Exitcode 2.

### Bayern – Koordinaten großer Flussgruppen (grouppack)

Im Vollbuild catcompact entfielen bei 135,23 s rund 377,9 MiB auf den
Gruppenprozess und 103,8 MiB auf den Modellprozess. Bereits die Donau
(Q1653), der erste Fluss der Vierergruppe, erreichte beim GeoJSON-Schritt
die Prozessspitze von 379,7 MiB. Die drei folgenden Flüsse erhöhten sie
nicht. Nach der Donau meldete der Store null Datensätze, die RSS blieb
bei rund 291 MiB. Mit Prozessende wird der ganze Adressraum freigegeben.

Beim Einlesen der privaten Gruppendaten werden ab 16.384 Koordinaten die
Knoten nach ID sortiert und bei bitgenauer Darstellbarkeit kompakt abgelegt.
Die Traversierungsreihenfolge bleibt separat erhalten. Der Test
large_batch_roundtrip_preserves_coordinates_and_falls_back_losslessly
prüft auch den Rückfall auf die HashMap bei negativem Nullwert.

Gezielte Auswahl Q1653, Q1658711, Q1658780 und Q166301, ein Worker,
Vierergruppe, ohne parallele Kompilierung. Ein erster Kontrolllauf während
der Kompilierung erreichte nur 273,6 MiB im Kind und wurde wiederholt.

| RSS in MiB | groupclean | grouppack |
| --- | ---: | ---: |
| Modellstart Donau im Kind | 90,2 | 55,0 |
| Nach Freigabe des Donau-Datensatzes im Kind | 287,7 | 261,4 |
| Spitze Gruppenprozess laut Betriebssystem | 376,6 | 356,5 |
| Prozessbaum während Gruppe, Stichproben | 435,3 | 405,6 |
| Prozessbaum gesamter Vier-Fluss-Lauf | 506,6 | 495,4 |

Beide Läufe dauerten rund 70 s. Strukturelle QA, Status, 12 Flussdateien
und 22 Gewässerdateien stimmen überein. Unter 541 öffentlichen Dateien
änderten sich nur die Zeitstempel in Impressum und Statistik. Der kleinere
Elternprozess bei vier Zielen erlaubt keine Hochrechnung auf den Vollbuild.

### Bayern – fortlaufende Flussberichte (parentrows)

Der isolierte Modellprozess schreibt die fertigen Berichtszeilen in eine
temporäre Datei und kopiert sie beim atomaren Schreiben des Checkpoints
in das JSON-Array. Der Gruppenauftrag wird direkt serialisiert und vor
dem Warten auf das Kind freigegeben. Der Vollbuild enthält zusätzlich
die kompakten Gruppenkoordinaten aus grouppack.

| Messpunkt in MiB | catcompact | parentrows |
| --- | ---: | ---: |
| Modellprozess bei der Donau-Gruppenspitze | 103,8 | 97,5 |
| Modellprozess nach 8.000 Zielen | 253,5 | 121,5 |
| Modellprozess nach 16.042 Zielen | 294,7 | 62,3 |
| Prozessbaum während Regionalphase | 528,0 | 525,4 |
| Prozessbaum während Gruppen | 528,1 | 467,6 |
| Prozessbaum während Katalog | 487,4 | 470,9 |
| Gesamtspitze | 528,1 | 525,4 |

Ein Worker, Vierergruppen, Laufzeit 949,5 bzw. 955,6 Sekunden. Einzelne
RSS-Stichproben hängen auch vom Speicherdruck ab. Die Gruppendifferenz
umfasst beide Änderungen. Die Spitze bei 63,77 s liegt vor der ersten
Gruppe. Alle 16.042 Berichtszeilen vorhanden, retained_after durchgehend
null, QA und Status gleich. Q130376240 und Q1644 fehlen weiterhin
Hauptflusskanten. 48.120 Fluss- und 13.984 Gewässerdateien bytegleich laut
Prüfsummen, unter 83.305 öffentlichen Dateien nur die Zeitstempel in
Impressum und Statistik geändert.

### Bayern – kompakte ID-Mengen (compactids)

Die ID-Mengen halten den Belegungszustand getrennt vom Schlüssel und
berechnen den Hash beim Umordnen erneut. Für einzelne i64-IDs sinkt der
Speicher der beiden Arrays von 25 auf 9 Byte je Platz. Leere und gelöschte
Plätze bleiben unterscheidbar. Die Kopie gleich großer Tabellen nutzt
die bereits reservierten Arrays.

Die isolierte Regionalphase erreichte 416,1 statt 476,4 MiB, die
Archivierung dauerte 24,45 statt 24,88 s. Die ersten 674.667.808 Bytes
des Archivs und die Offsets sind identisch. Im dekodierten Verzeichnis
weichen nur Laufzeiten und programmabhängige Cache-Signaturen ab.

| RSS-Summe im Prozessbaum, ein Worker, Vierergruppen | parentrows | compactids |
| --- | ---: | ---: |
| Regionalprozess aktiv | 525,4 MiB | 466,9 MiB |
| Flussgruppenprozess aktiv | 467,6 MiB | 467,1 MiB |
| Katalogprozess aktiv | 470,9 MiB | 489,8 MiB |
| Gesamtspitze | 525,4 MiB | 499,4 MiB |
| Laufzeit ab Shell-Aufruf | 955,6 s | 952,1 s |

Die höchste Stichprobe bei 951,91 s war die letzte vor Prozessende.
Nach Ende des Rust-Prozesses entfielen 510.448 KiB auf Python und 912 KiB
auf die Shell. Die CLI liest den vollständigen Bericht aus stdout ein.
Bei rund 200 ms Abtastabstand und nur 0,625 MiB Abstand zur Zielmarke
kann eine kurze Überschreitung unentdeckt bleiben. Die Beobachtung gilt
für diesen Lauf und ist keine garantierte Speichergrenze.

Alle 16.042 Statuswerte und die strukturelle QA stimmen überein. Für
Q130376240 und Q1644 fehlen weiterhin Hauptflusskanten. Die Prüfsummen
aller 48.120 Fluss- und 13.984 Gewässerdateien stimmen überein. Unter
83.305 öffentlichen Dateien änderten sich nur die Zeitstempel in Impressum
und Statistik. Alle Zähler in retained_after sind null.

### Bayern – kompakte CLI-Ausgabe (clisummary)

Nach dem Speichern des vollständigen Berichts beschränkt Rust die
stdout-Ausgabe für die Python-CLI auf die Abschlussdaten. Im Standardmodus
bleiben die Zeilen mit Fehlern und Review-Hinweisen erhalten. Mit `--stats`
kommen die Phasenzeiten der gemessenen Flüsse hinzu. Die Python-Logik zur
Auswahl der zehn langsamsten Flüsse bleibt unverändert. Direkte Aufrufe
ohne `--cli-report` liefern weiterhin den vollständigen Bericht.

| RSS-Stichproben, ein Worker, Vierergruppen, ohne --stats | compactids | clisummary |
| --- | ---: | ---: |
| Python-CLI allein, Maximum | 498,5 MiB | 18,1 MiB |
| Prozessbaum während Regionalphase | 466,9 MiB | 456,2 MiB |
| Prozessbaum während Flussgruppen | 467,1 MiB | 454,6 MiB |
| Prozessbaum während Katalogaufbau | 489,8 MiB | 474,1 MiB |
| Gesamtspitze | 499,4 MiB | 474,1 MiB |
| Laufzeit ab Shell-Aufruf | 952,1 s | 948,9 s |

Die letzte Stichprobe des neuen Laufs lag noch vor dem Ende des
Rust-Prozesses. Eine kurze Spitze bei der Berichtsübernahme kann im
Abstand von rund 200 ms unbemerkt bleiben. Die Änderungen an stdout
wirken erst nach den drei Rust-Phasen. Deren Schwankungen lassen sich
der kompakteren Ausgabe nicht zuschreiben.

Der gespeicherte Bericht umfasst 60.219.631 Bytes mit 16.042 Flusszeilen.
Alle Zähler in retained_after sind null. Strukturelle QA und Status sind
gleich, für Q130376240 und Q1644 fehlen weiterhin Hauptflusskanten. Die
Prüfsummen aller 48.120 Fluss- und 13.984 Gewässerdateien stimmen überein.
Unter 83.305 öffentlichen Dateien unterscheiden sich nur die Zeitstempel
in Impressum und Statistik. Integrationstests vergleichen die formatierte
Ausgabe mit dem vollständigen Bericht für beide CLI-Modi.

### Bayern – Statistik mit einem und zwei Workern (clistats1, clistats2)

Zwei aufeinanderfolgende Vollbuilds mit `--stats`, Vierergruppen und
demselben Release-Binary wie clisummary. Die CLI lief über denselben
Python-Einstiegspunkt mit einem zusätzlichen atexit-Aufruf für
`getrusage(RUSAGE_SELF).ru_maxrss` (macOS, Bytes). Dieser Wert erfasst
auch kurze Spitzen der Python-CLI. Für den Prozessbaum wurden die RSS-Werte
wie bisher ungefähr alle 200 ms summiert. Dabei können kurze Spitzen
fehlen und geteilte Seiten mehrfach gezählt werden.

| Messwert mit Statistik | 1 Worker | 2 Worker |
| --- | ---: | ---: |
| Python-CLI allein, Betriebssystemmaximum | 83,6 MiB | 82,1 MiB |
| Prozessbaum während Regionalphase | 465,2 MiB | 465,3 MiB |
| Prozessbaum während Flussgruppen | 474,5 MiB | 472,4 MiB |
| Prozessbaum während Katalogaufbau | 492,8 MiB | 479,2 MiB |
| Gesamtspitze | 492,8 MiB | 479,2 MiB |
| Laufzeit ab Shell-Aufruf | 951,9 s | 763,9 s |

Der Lauf mit zwei Workern dauerte 188 Sekunden (19,8 %) weniger. Alle
4.011 Gruppen sind im Bericht als parallel ausgewiesen, im Vergleichslauf
als seriell. Beide Maxima traten beim Katalogaufbau auf. Die Einzelmessungen
belegen weder eine generelle RAM-Ersparnis durch Parallelisierung noch
eine harte Obergrenze von 500 MiB. Die Standardeinstellungen bleiben gleich.

Die komplette Abschlussausgabe einschließlich der zehn langsamsten Flüsse
stimmte in beiden Läufen mit der aus dem jeweiligen vollständigen Bericht
erzeugten Ausgabe überein. Je 16.042 Flusszeilen, alle retained_after-Zähler
null. Gegenüber clisummary unveränderte strukturelle QA und Statuswerte
einschließlich fehlender Hauptflusskanten bei Q130376240 und Q1644.
Alle 48.120 Fluss- und 13.984 Gewässerdateien stimmen laut Prüfsummen
überein. Unter 83.305 öffentlichen Dateien änderten sich ausschließlich die
Build-Zeitstempel in Impressum und Statistik.

### Bayern – vier Worker mit Statistik (clistats4)

Gleiches Release-Binary, gleiche Bayern-PBF und Messmethode wie clistats2.
Nur die Workerzahl und der neue Ausgabeordner wurden geändert.

| Messwert mit Statistik und Vierergruppen | 1 Worker | 2 Worker | 4 Worker |
| --- | ---: | ---: | ---: |
| Python-CLI allein, Betriebssystemmaximum | 83,6 MiB | 82,1 MiB | 84,3 MiB |
| Prozessbaum während Regionalphase | 465,2 MiB | 465,3 MiB | 465,5 MiB |
| Prozessbaum während Flussgruppen | 474,5 MiB | 472,4 MiB | 516,7 MiB |
| Prozessbaum während Katalogaufbau | 492,8 MiB | 479,2 MiB | 494,0 MiB |
| Gesamtspitze | 492,8 MiB | 479,2 MiB | 516,7 MiB |
| Laufzeit ab Shell-Aufruf | 951,9 s | 763,9 s | 639,3 s |

Vier Worker verkürzten die Laufzeit gegenüber zwei Workern um 124,6 s
(16,3 %). In 4.010 Gruppen waren bis zu vier Worker aktiv, in der letzten
zwei. Alle fünf RSS-Stichproben über 500 MiB lagen zwischen 113,10 und
114,04 s in Gruppe 170 (Q1653, Q1658711, Q1658780, Q166301). Donau und
Amper wurden mit vier Workern in derselben Welle verarbeitet. Die Gruppe
dauerte 5,89 s gegenüber 9,07 s mit zwei Wellen bei zwei Workern.
Die Stichproben sind keine harte Speichergrenze. Für das Ziel von 500 MiB
bleiben zwei Worker die schnellste bisher getestete Einstellung darunter.

Die CLI-Statistik stimmt mit der Ausgabe aus dem vollständigen Bericht
überein. Alle 16.042 Statuswerte und die strukturelle QA entsprechen dem
Lauf mit zwei Workern. Für Q130376240 und Q1644 fehlen weiterhin
Hauptflusskanten. Alle retained_after-Zähler sind null. Die Prüfsummen
aller 48.120 Fluss- und 13.984 Gewässerdateien stimmen überein. Unter
83.305 öffentlichen Dateien änderten sich nur die Zeitstempel in Impressum
und Statistik. Die Standardeinstellungen bleiben unverändert.

### Bayern – vier Worker mit dynamischer Aufteilung (adaptive4)

Wie clistats4 mit vier Workern, Vierergruppen, isolierten Gruppenprozessen
und `--stats`. Die Größe der nächsten Welle wird vor dem Laden aus den
Knotenzahlen der Teilnetze bestimmt. Der Richtwert von 524.288 Knoten
liegt zwischen den beiden größten Gruppensummen des Referenzlaufs
(507.881 und 810.079). Ein einzelner größerer Fluss läuft allein. Die
Knotenzahl erfasst weder die Komplexität der Geometrien noch den gesamten
Speicher anderer Prozesse.

| Messwert | clistats4 | adaptive4 |
| --- | ---: | ---: |
| Prozessbaum während Regionalphase | 465,5 MiB | 464,3 MiB |
| Prozessbaum während Flussgruppen | 516,7 MiB | 487,6 MiB |
| Prozessbaum während Katalogaufbau | 494,0 MiB | 483,6 MiB |
| Gesamtspitze | 516,7 MiB | 487,6 MiB |
| Laufzeit ab Shell-Aufruf | 639,3 s | 641,4 s |

Nur Gruppe 170 wurde aufgeteilt. Die Donau (Q1653, 520.585 Knoten)
lief zuerst, danach Q1658711, Q1658780 und die Amper (Q166301) zusammen.
Die Gruppenzeit stieg von 5,89 auf 9,14 s. Bei 4.009 Gruppen waren vier
Worker gleichzeitig aktiv, die letzte Gruppe hatte zwei Aufträge. Die
höchste RSS-Summe wurde nach 114,15 s bei Gruppe 170 gemessen. Keine
Stichprobe überschritt 500 MiB. Einzelmessungen im Abstand von rund
200 ms können kurze Spitzen übersehen und geteilte Seiten mehrfach zählen.
Die Aufteilung wirkt nur in den isolierten Modellgruppen. Schwankungen
in den anderen Phasen lassen sich ihr nicht zuordnen.

Alle 16.042 Statuswerte und die strukturelle QA stimmen mit clistats4
überein. Für Q130376240 und Q1644 fehlen weiterhin Hauptflusskanten.
Alle retained_after-Zähler sind null. Die Statistik entspricht der aus dem
vollständigen Bericht erzeugten Ausgabe. Die Prüfsummen aller 48.120
Fluss- und 13.984 Gewässerdateien sind gleich. Unter 83.305 öffentlichen
Dateien änderten sich nur die Zeitstempel in Impressum und Statistik.

### Größeres Gebiet – Bayern und Österreich (bayat4)

Zwei getrennte Eingaben im selben Vollbuild mit vier Workern, Vierergruppen,
dynamischer Aufteilung und `--stats` wie adaptive4. Geofabrik-Auszüge
`bayern-261219.osm.pbf` und `austria-261219.osm.pbf`, jeweils Stand
2026-12-19 21:20:56 UTC. Die MD5-Prüfsummen beider Downloads stimmen
mit den Angaben von Geofabrik überein. Zusammen 1.679.826.765 Bytes.
Es wurden 10.676.182 Knoten, 956.107 Wege und 6.124 Relationen importiert.

| Messwert | Bayern | Bayern und Österreich |
| --- | ---: | ---: |
| Flussziele | 16.042 | 39.436 |
| Gebietsgrenzen, Prozessbaum | 366,1 MiB | 885,3 MiB |
| Regionalphase, Prozessbaum | 464,3 MiB | 1.494,9 MiB |
| Flussgruppen, Prozessbaum | 487,6 MiB | 820,1 MiB |
| Katalogaufbau, Prozessbaum | 483,6 MiB | 1.113,1 MiB |
| Python-CLI allein, Betriebssystemmaximum | 83,7 MiB | 182,2 MiB |
| Gesamtspitze | 487,6 MiB | 1.494,9 MiB |
| Laufzeit ab Shell-Aufruf | 641,4 s | 1.704,2 s |

Die höchste RSS-Summe trat nach 85,54 s beim Regionalimport auf. Der
Regionalprozess selbst meldete bereits vor der Auswahl 1.465,1 MiB Spitze.
Bei der ersten doppelten oder absteigenden Knoten-ID lädt
`node_store::Import::push` den sortierten Dateibestand in eine HashMap.
Der Import nutzt denselben Speicher für beide Eingabedateien. Als nächster
Versuch bietet sich ein dateibasiertes Zusammenführen sortierter Teilfolgen
an. Dabei müssen die Position des ersten Auftretens und die Koordinaten
des letzten Auftretens erhalten bleiben. Der Anteil der HashMap am
Spitzenwert wurde nicht separat gemessen. Eingabegröße und Zahl der
Dateien änderten sich gleichzeitig.

Drei von 9.859 Gruppen liefen in mehreren Wellen. Nur in Gruppe 225
(Inn, 542,9 MiB) und 259 (Donau, 820,1 MiB) wurden mehr als 500 MiB
gemessen. Beide großen Teilnetze liefen jeweils allein. Die Donau enthielt
1.365.461 Knoten. Bei der höchsten Stichprobe der Gruppe entfielen
633,4 MiB auf den Gruppenprozess. Auch der Rust-Prozess für den
Abschlussbericht erreichte für sich 978,6 MiB. Weniger Worker allein
lösen diese Spitzen nicht. Stichprobenabstand rund 200 ms, geteilte
Seiten können mehrfach gezählt werden.

39.434 Flüsse gerendert, 8.705 stehende Gewässer veröffentlicht.
Q1644 und Q20826111 fehlten Hauptflusskanten. Die CLI-Statistik stimmt
mit der aus dem vollständigen Bericht erzeugten Ausgabe überein, alle
retained_after-Zähler sind null. Nach dem Build wurden die Größen und
SHA-256-Prüfsummen von 118.302 Flussdateien, 26.116 Gewässerdateien und
193.242 Veröffentlichungsdateien direkt gegen den Bericht geprüft.
Keine Abweichungen. Das ist eine Integritätsprüfung für diesen Lauf,
kein Vergleich mit einer unabhängigen Referenz für das größere Gebiet.

### Bayern und Österreich – dateibasiertes Zusammenführen (merge4)

Gleiche PBF-Dateien in derselben Reihenfolge und dieselben Einstellungen
wie bayat4. Der Importer führt die Knoten der nächsten Quelle mit der
bisherigen Tabelle sequenziell zusammen. Beide Dateien existieren dabei
zeitweise nebeneinander. Die RAM-Puffer für die Koordinaten umfassen je
256 KiB zum Lesen und Schreiben. Knotenreihenfolge, Tags und die übrigen
Objekte benötigen weiterhin eigenen Speicher. Bei einem ID-Rücksprung
innerhalb einer Quelle bleiben die bis dahin zusammengeführten Koordinaten
dateibasiert. Der restliche Teil dieser Quelle wird im RAM gesammelt.

| Messwert | bayat4 | merge4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 885,3 MiB | 519,3 MiB |
| Regionalphase, Prozessbaum | 1.494,9 MiB | 1.065,5 MiB |
| Flussgruppen, Prozessbaum | 820,1 MiB | 911,9 MiB |
| Katalogaufbau, Prozessbaum | 1.113,1 MiB | 955,7 MiB |
| Gesamtspitze | 1.494,9 MiB | 1.065,5 MiB |
| Laufzeit ab Shell-Aufruf | 1.704,2 s | 1.698,5 s |

Die höchste RSS-Summe sank um 429,4 MiB (28,7 %). Der Regionalprozess
allein meldete bis zum Beginn der Zielauswahl 1.025,8 statt 1.465,1 MiB
Spitze. Sein Import dauerte 5,6 statt 8,0 s. Die höchste Stichprobe im
Prozessbaum lag nach 123,77 s während der Archivierung. Das Regionalarchiv
hat in beiden Läufen 1.928.472.928 Bytes. Die Spitze der Flussgruppen lag
erneut bei Gruppe 259 mit der Donau. Aus je einem Lauf lässt sich nicht
ableiten, wodurch der Gruppenwert gestiegen und der Katalogwert gesunken
ist. RSS-Stichproben alle rund 200 ms können kurze Spitzen übersehen und
geteilte Seiten mehrfach erfassen.

Alle 337.660 Dateien wurden auf Größe und SHA-256 gegen den neuen Bericht
geprüft. Gegenüber bayat4 stimmen die Prüfsummen aller 118.302 Flussdateien
und 26.116 Gewässerdateien überein. Von 193.242 Veröffentlichungsdateien
änderten sich nur die Zeitstempel in Impressum und Statistik. Die
strukturelle QA und alle 39.436 Statuswerte blieben gleich. Q1644 und
Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik stimmt
mit dem Bericht überein, alle retained_after-Zähler sind null.

### Bayern und Österreich – räumlich gruppierte Indexblöcke (tiles4)

Bei aktivem Regionalarchiv bestimmt GEOS beim Aufbau die Reihenfolge der
Treffer. Bei mehr als 1.000 Objekten je Index werden die Begrenzungsrahmen
in dieser Reihenfolge auf diskrete Blöcke von bis zu 100 Einträgen verteilt.
Die Auswahl prüft die hierarchisch zusammengefassten Blockgrenzen im RAM
und liest nur überlappende Blöcke. Der Cache hat je Index 16 Plätze mit
je 4.000 Bytes Nutzdaten. Im Vollbuild wurden drei Indizes mit insgesamt
341.198 Einträgen in 3.414 Blöcke aufgeteilt. Die GEOS-Bäume werden für
den Aufbau weiterhin einzeln benötigt. Die Aufteilung betrifft weder die
gesamte Quelldatenhaltung noch den Import.

Im isolierten Vorher-Nachher-Vergleich sank der genutzte Heap direkt vor
der ersten Auswahl von 667,8 auf 585,2 MiB. Nach 39.000 Zielen waren es
710,7 bzw. 628,2 MiB. Die isolierte RSS-Spitze lag bereits beim Import
und betrug 1.057,0 bzw. 1.074,6 MiB. Die Archivierung dauerte 79,80 bzw.
79,41 s. Alle 2.184.701.296 Bytes vor dem Archivverzeichnis und die drei
Offsets stimmen überein. Im dekodierten Verzeichnis weichen nur Laufzeiten
und vom Programmhash abhängige Signaturen ab.

| Vollbuild, vier Worker, Vierergruppen, Statistik | merge4 | tiles4 |
| --- | ---: | ---: |
| RSS des Regionalprozesses direkt nach dem Indexaufbau | 830,2 MiB | 788,1 MiB |
| Gebietsgrenzen, Prozessbaum | 519,3 MiB | 524,3 MiB |
| Regionalphase, Prozessbaum | 1.065,5 MiB | 1.036,6 MiB |
| Flussgruppen, Prozessbaum | 911,9 MiB | 922,2 MiB |
| Katalogaufbau, Prozessbaum | 955,7 MiB | 1.132,4 MiB |
| Gesamtspitze | 1.065,5 MiB | 1.132,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.698,5 s | 1.699,9 s |

Die höchste Stichprobe lag diesmal im separaten Katalogprozess mit seinen
Elternprozessen, nach Ende des Regionalprozesses. Diese beiden Einzelmessungen
zeigen keine Senkung der Gesamtspitze und erlauben keine kausale Zuordnung
der Schwankungen beim Katalogaufbau. RSS-Summen alle rund 200 ms können
kurze Spitzen übersehen und geteilte Seiten mehrfach erfassen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht überein.
Gegenüber merge4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die strukturelle QA und alle 39.436 Statuswerte blieben gleich. Bei Q1644 und
Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem
Bericht überein, alle retained_after-Zähler sind null.

### Bayern und Österreich – Knotenlisten der Wege und Koordinatenfenster (source4)

Beim dateibasierten Regionalimport und beim Wiederherstellen des
Katalog-Snapshots werden die Knoten-IDs der Wege blockweise in anonyme
Dateien geschrieben. Ein Block schließt nach mindestens 131.072 IDs
oder 16.384 Wegeinträgen. Ein einzelner Weg bleibt zusammenhängend.
Jeder Weg verweist auf seinen Abschnitt der schreibgeschützten Abbildung.
Der letzte Verweis gibt die Abbildung frei. Das Betriebssystem verwaltet
die residenten Seiten. Ein vollständiger Durchlauf kann daher weiterhin
alle Seiten einlesen. Die Wegtabelle mit Tags und die Relationen bleiben
während der Auswahl im Speicher.

Der Snapshot kopiert die Koordinaten direkt aus der Quelldatei. Beim
Packen liest der Prozess jeweils bis zu 65.536 Datensätze (1,5 MiB)
über eine eigene kurzlebige Abbildung. Bei nicht exakt darstellbaren
Werten bleibt die Originaltabelle verfügbar.

| Isolierter Regionalprozess | vorher | source4 |
| --- | ---: | ---: |
| RSS-Spitze bis zum Ende des Imports einschließlich Packen | 1.151,4 MiB | 815,4 MiB |
| RSS-Spitze des Regionalprozesses | 1.151,4 MiB | 995,2 MiB |
| Genutzter Heap vor der ersten Auswahl | 583,4 MiB | 490,4 MiB |
| Genutzter Heap nach 39.000 Zielen | 626,5 MiB | 533,5 MiB |
| RSS nach 39.000 Zielen | 735,9 MiB | 881,0 MiB |

Die niedrigere Heap-Belegung führt nicht in jeder Phase zu weniger RSS.
Alle 2.184.701.296 Bytes vor dem Archivverzeichnis und die drei Offsets
stimmen überein. Das dekodierte Verzeichnis stimmt nach Ausschluss der
Laufzeiten und Cache-Signaturen überein.

| Vollbuild, vier Worker, Vierergruppen, Statistik | tiles4 | source4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 524,3 MiB | 524,0 MiB |
| Regionalphase, Prozessbaum | 1.036,6 MiB | 1.014,5 MiB |
| Flussgruppen, Prozessbaum | 922,2 MiB | 912,6 MiB |
| Katalogaufbau, Prozessbaum | 1.132,4 MiB | 1.011,6 MiB |
| Gesamtspitze | 1.132,4 MiB | 1.014,5 MiB |
| Laufzeit ab Shell-Aufruf | 1.699,9 s | 1.701,9 s |

Die gemessene Gesamtspitze sank in diesem Lauf um 10,4 %. Die Schwankungen
beim Katalogaufbau und die RSS-Stichproben des Prozessbaums im Abstand von
rund 200 ms begrenzen die Aussagekraft des Einzelvergleichs. Das Ziel von
500 MiB für beide Länder zusammen bleibt offen.

Alle 337.660 Dateien stimmen mit dem Build-Bericht überein. Gegenüber
tiles4 unterscheiden sich ausschließlich die Zeitstempel in Impressum und
Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.

### Bayern und Österreich – Weg-Metadaten und Relationen (meta4)

Die strukturelle QA läuft vor dem Indexaufbau auf den vollständigen
Objekten. Bei aktivem Regionalarchiv schreibt der Prozess danach 675.742
von 956.107 Wegen und alle 6.124 Relationen in zwei anonyme Dateien
mit insgesamt 181.202.916 Bytes. Wege mit ausschließlich indexrelevanten
Tags bleiben unverändert. Die übrigen Wege behalten im RAM ihre
Knotenverweise, den normalisierten Namen und die vorhandenen Tags
waterway, wikidata, water, natural, barrier und bridge. Bei Relationen
bleiben die Mitglieder, die für die Auswahl relevanten Rollen und Tags
einschließlich der konfigurierten Strukturregeln erhalten.

Die beiden nach ID sortierten Verzeichnisse enthalten pro Eintrag eine
ID und eine Startposition. Der nächste Eintrag oder das Dateiende begrenzt
den Datensatz. Für Signatur und Archiv liest der Prozess die Originale
einzeln in einen wiederverwendeten Puffer. Nach der letzten Auswahl
entfallen die Dateien und ihre Verzeichnisse. Erweiterungen der Auswahl
um weitere Tags oder Rollen müssen auch die Feldauswahl in
`regional_source.rs` berücksichtigen. Import, Gruppierung, QA und der
separate Katalogprozess benötigen weiterhin vollständige Daten.

| Isolierter Regionalprozess | vorher | HashMap | sortiertes Verzeichnis |
| --- | ---: | ---: | ---: |
| Genutzter Heap vor der ersten Auswahl | 490,4 MiB | 402,8 MiB | 384,7 MiB |
| Genutzter Heap nach 39.000 Zielen | 533,5 MiB | 443,9 MiB | 425,8 MiB |
| RSS nach 39.000 Zielen | 577,0 MiB | 730,6 MiB | 741,7 MiB |
| RSS-Spitze | 999,1 MiB | 1.033,2 MiB | 995,4 MiB |
| Archivierung | 87,12 s | 84,73 s | 85,67 s |

Beim Versuch mit sortiertem Verzeichnis gab die explizite macOS-
Speicherfreigabe nach der Partitionierung 0 MiB zurück. Sie bleibt im
Vollbuild wie an den übrigen Messpunkten optional. Der genutzte Heap
sinkt deutlich. Die RSS-Werte schwanken und liegen nach 39.000 Zielen
höher als zuvor. Beide Versuche erzeugten identische 2.184.701.296 Bytes
vor dem Archivverzeichnis und dieselben drei Offsets. Im Verzeichnis
wurden Laufzeiten und Cache-Signaturen vom Vergleich ausgenommen.
Ein separater Test prüft die Signatur mit identischem Kontext.

| Vollbuild, vier Worker, Vierergruppen, Statistik | source4 | meta4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 524,0 MiB | 469,2 MiB |
| Regionalphase, Prozessbaum | 1.014,5 MiB | 962,3 MiB |
| Flussgruppen, Prozessbaum | 912,6 MiB | 913,2 MiB |
| Katalogaufbau, Prozessbaum | 1.011,6 MiB | 1.009,8 MiB |
| Gesamtspitze | 1.014,5 MiB | 1.009,8 MiB |
| Laufzeit ab Shell-Aufruf | 1.701,9 s | 1.701,4 s |

Die Gesamtspitze lag diesmal im Katalogaufbau. 4,7 MiB Differenz bei
rund 200 ms Stichprobenabstand belegen keine dauerhafte Verbesserung.
Auch die unveränderte Gebietsphase schwankt. Alle 337.660 Dateien stimmen
in Größe und SHA-256 mit dem Bericht überein. Gegenüber source4 änderten
sich nur die Zeitstempel in Impressum und Statistik. Strukturelle QA und
alle 39.436 Statuswerte blieben gleich. Für Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein und alle retained_after-Zähler sind null.

### Bayern und Österreich – getrennte Katalogdaten (catpart4)

Bei aktivem `FLUSSDIAGRAMME_FINALIZATION_ARCHIVE=1` schreibt der
Regionalprozess die 39.436 bereits ermittelten Flussgruppen als Folge
einzelner JSON-Objekte ans Ende des geprüften Archivs. Veröffentlichung
und Gewässerauswahl lesen die Gruppen nacheinander und wenden jeweils
ihre eigenen Filter an. Die Katalogübergabe enthält 403.779 von 956.107
Wegen und 2.507 von 6.124 Relationen. Der Katalog behält die Geometrien
der Flussgruppen und der möglichen Gewässerpolygone. Original-Tags und
Tag-Reihenfolge bleiben für Polygonkandidaten und Mitgliedswege erhalten.
Auch unvollständige Multipolygone müssen ihre Mitgliedswege weiterhin von
der Einzelauswahl ausschließen. Die vollständige Koordinatentabelle bleibt
erforderlich. Die Archivgröße sank von 644.865.199 auf 391.429.528 Bytes.

| Vollbuild, vier Worker, Vierergruppen, Statistik | meta4 | catpart4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 469,2 MiB | 528,4 MiB |
| Regionalphase, Prozessbaum | 962,3 MiB | 955,3 MiB |
| Flussgruppen, Prozessbaum | 913,2 MiB | 978,6 MiB |
| Katalogaufbau, Prozessbaum | 1.009,8 MiB | 645,8 MiB |
| Gesamtspitze | 1.009,8 MiB | 988,8 MiB |
| Laufzeit ab Shell-Aufruf | 1.701,4 s | 1.700,0 s |

Im Katalogaufbau lag die gemessene Spitze um 36,0 % niedriger. Die
Gesamtspitze lag diesmal beim Build-Bericht, dessen Prozess allein
981,7 MiB erreichte. Die Differenz von 2,1 % für den gesamten Build
ist angesichts schwankender Phasenspitzen und einer Abtastung alle
rund 200 ms nur ein Einzelvergleich. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber meta4 unterscheiden sich nur die Zeitstempel in
Impressum und Statistik. Die strukturelle QA und alle Statuswerte sind
identisch. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein, alle retained_after-Zähler
sind null.

### Bayern und Österreich – flussweiser Build-Bericht (streamreport4)

Der Hauptprozess liest bei getrennter Finalisierung und bei vollständiger
Wiederverwendung des Builds das Feld `rivers` zeilenweise. Er prüft jeden
Status und schreibt das Ergebnis in eine anonyme Datei. Bei kompakter
CLI-Ausgabe entsteht parallel eine zweite Datei nur für die angeforderten
Angaben. Die vollständige Berichtsdatei wird atomar ersetzt. Die Ausgabe
auf stdout liest direkt aus der jeweiligen Datei. Das benötigt zusätzlichen
temporären Plattenplatz. Weitere Felder wie die Dateilisten der Website und
Gewässer werden weiterhin vollständig eingelesen. Der separate Prüfschritt
des Finalisierungsprozesses hält die für ihn benötigten Dateinachweise.

| Vollbuild, vier Worker, Vierergruppen, Statistik | catpart4 | streamreport4 |
| --- | ---: | ---: |
| Bericht, Spitzen-RSS des Hauptprozesses | 981,7 MiB | 234,7 MiB |
| Bericht, RSS des Hauptprozesses nach Abschluss | 721,3 MiB | 22,5 MiB |
| Bericht einschließlich Cache-Nachweis | 73,7 s | 72,8 s |
| Gebietsgrenzen, Prozessbaum | 528,4 MiB | 527,3 MiB |
| Regionalphase, Prozessbaum | 955,3 MiB | 961,7 MiB |
| Flussgruppen, Prozessbaum | 978,6 MiB | 892,6 MiB |
| Katalogaufbau, Prozessbaum | 645,8 MiB | 648,5 MiB |
| Gesamtspitze | 988,8 MiB | 961,7 MiB |
| Laufzeit ab Shell-Aufruf | 1.700,0 s | 1.697,4 s |

Der Hauptprozess erreicht beim Bericht eine um 747,0 MiB niedrigere
Spitze. Die Gesamtspitze lag in der Regionalphase. Der Einzelvergleich
der Prozessbäume mit rund 200 ms Abtastabstand unterliegt Schwankungen,
insbesondere bei der parallelen Verarbeitung. Das Ziel von 500 MiB für
beide Länder zusammen bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht überein.
Im Vergleich zu catpart4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
entspricht dem vollständigen Bericht. Alle retained_after-Zähler sind null.

### Bayern und Österreich – Flussgruppen und Knoten-Weg-Index (group4)

Nach der Ermittlung der Zusammenhangskomponenten liefert die Gruppierung
jeweils eine Flussgruppe. Die Katalogübergabe schreibt sie vor der
regionalen Auswahl direkt hinter die Koordinaten. Die Metadaten folgen
am Ende. Beide Leser begrenzen den Gruppenstrom anhand der Dateipositionen
im Kopf. Bei expliziten Zielen ohne Review und ohne Katalogübergabe ist
der Aufbau der JSON-Eigenschaften entbehrlich. Die Komponenten und ihre
Weg-IDs werden weiterhin gemeinsam ermittelt.

Ein zusätzlicher Durchlauf über die Knotenverweise bestimmt den benötigten
Wertebereich. Beim gemeinsamen Extrakt passen Knotendifferenz und
Eingabeposition des Wegs in 64 Bit. Die Sortierdatei benötigt dadurch
8 statt 16 Bytes je Vorkommen. An Verzweigungen bestimmen die Original-IDs
die Reihenfolge. Die Position bleibt direkt am Eintrag erhalten. Damit
entfallen das nachträgliche Sortieren der Weg-IDs und die binäre Suche für
jedes der 11.352.544 eindeutigen Paare. Für breitere Wertebereiche bleibt
das bisherige 16-Byte-Format verfügbar.

| Isolierter Regionalprozess | vorher | group4 |
| --- | ---: | ---: |
| RSS-Spitze bis zum Start der strukturellen QA | 963,5 MiB | 946,2 MiB |
| RSS bei fertig aufgebautem Index | 893,7 MiB | 880,6 MiB |
| RSS-Spitze des gesamten Prozesses | 983,0 MiB | 946,2 MiB |

Die zusätzlichen Messpunkte zeigen im neuen Lauf 946,1 MiB RSS nach
Ermittlung der Komponenten, 699,8 MiB nach der Gruppenauswahl und
843,9 MiB direkt vor dem Indexaufbau. Der genutzte Heap betrug an
diesen Stellen 467,0, 454,1 und 354,2 MiB. Dateiseiten und vom Allocator
zurückgehaltene Seiten können die RSS zusätzlich beeinflussen. Die
2.184.701.296 Bytes vor dem Archivverzeichnis und die drei Offsets stimmen
überein. Das Verzeichnis stimmt nach Ausschluss von Laufzeiten und
Cache-Signaturen überein.

| Vollbuild, vier Worker, Vierergruppen, Statistik | streamreport4 | group4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 527,3 MiB | 515,9 MiB |
| Regionalphase, Prozessbaum | 961,7 MiB | 946,1 MiB |
| Flussgruppen, Prozessbaum | 892,6 MiB | 900,7 MiB |
| Katalogaufbau, Prozessbaum | 648,5 MiB | 648,6 MiB |
| Gesamtspitze | 961,7 MiB | 946,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.697,4 s | 1.703,3 s |

Im Vollbuild erreichte der Regionalprozess allein bis zum Ende des
Indexaufbaus 807,8 MiB Spitzen-RSS. Erst bei der Archivierung stieg
dieser Wert auf 893,3 MiB. Bei 28.000 Zielen waren es 893,1 MiB RSS.
Die Differenz der Gesamtspitzen von rund 1,6 % ist ein Einzelvergleich
mit etwa 200 ms Stichprobenabstand. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber streamreport4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Die strukturelle QA und alle 39.436 Statuswerte
sind gleich. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein, alle retained_after-Zähler
sind null.

### Bayern und Österreich – dateibasierte Archivverzeichnisse (loc4)

Die temporären Verzeichnisse für gemeinsam genutzte Datensätze liegen
während der Flussauswahl in zwei anonymen Dateien. Jeder der 956.107 Wege
und jede der 6.124 Relationen erhält einen Platz für ID, Start und Ende.
Die Dateien belegen zusammen 23.093.544 Bytes. Bei der ersten Verwendung
schreibt der Prozess den Datensatz ins gemeinsame Archiv und trägt seine
Position ein. Spätere Auswahlen nutzen dieselbe Position. Das Archiv
enthält wie zuvor 736.186 Wege und 6.098 Relationen.

Zum Aufbau wird pro Objekttyp kurzzeitig eine sortierte Liste aller IDs
benötigt. Danach bleiben die erste ID je 128 Einträge und bis zu 256
Blöcke je Datei im Speicher. Bei 39.000 Zielen enthielten die beiden
Block-Caches zusammen 933.408 Bytes Nutzdaten. Der Prozess schreibt
geänderte Blöcke erst beim Verdrängen zurück. Nach der letzten Auswahl
entfallen auch die noch nicht zurückgeschriebenen Blöcke. Der fertige
Build benötigt die Verzeichnisse nicht mehr.

| Isolierter Regionalprozess | group4 | loc4 |
| --- | ---: | ---: |
| Genutzter Heap vor der ersten Auswahl | 383,7 MiB | 383,7 MiB |
| Genutzter Heap nach 39.000 Zielen | 424,7 MiB | 393,5 MiB |
| RSS nach 39.000 Zielen | 695,9 MiB | 720,0 MiB |
| RSS-Spitze | 944,5 MiB | 946,0 MiB |
| Archivierung | 85,08 s | 88,25 s |

Die Referenzmessung wurde ohne parallel laufende Kompilierung wiederholt.
Die Heap-Einsparung von 31,2 MiB führte hier zu keiner Senkung der
RSS-Spitze. Die 2.184.701.296 Bytes vor dem Archivverzeichnis und alle
drei Offsets stimmen überein. Das dekodierte Verzeichnis stimmt nach
Ausschluss der Laufzeiten und Cache-Signaturen überein.

| Vollbuild, vier Worker, Vierergruppen, Statistik | group4 | loc4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 515,9 MiB | 525,3 MiB |
| Regionalphase, Prozessbaum | 946,1 MiB | 939,1 MiB |
| Flussgruppen, Prozessbaum | 900,7 MiB | 914,1 MiB |
| Katalogaufbau, Prozessbaum | 648,6 MiB | 692,9 MiB |
| Gesamtspitze | 946,1 MiB | 939,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.703,3 s | 1.705,8 s |

Die Gesamtspitze lag erneut bei der Archivierung. Die Differenz von
7 MiB belegt bei den beobachteten Schwankungen und rund 200 ms
Abtastabstand keine dauerhafte Senkung. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber group4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. CLI-Statistik
und Bericht stimmen überein, alle retained_after-Zähler sind null.

### Bayern und Österreich – getrennte Prozesse für Import und Index (splitreg4)

Mit aktivem Regionalarchiv und `FLUSSDIAGRAMME_REGION_PROCESS=1` führt
`region-import` den PBF-Import, die Gruppierung, die Zielauswahl, die
strukturelle Prüfung und die Partitionierung aus. Erst nach erfolgreichem
Ende dieses Prozesses liest `region` die Übergabe, baut den Index und
archiviert die Flussauswahlen. Die temporäre Datei enthält die Koordinaten,
die Originaldatensätze mit ihren Positionen, die reduzierten Indexdaten
und das Ergebnis der Zielauswahl. Der Empfänger prüft die Objektzahlen
und übernimmt die ursprünglichen Tags und Rollen für die Signaturen.
Der Speicher des Importprozesses wird vor dem Einlesen frei. Temporär
müssen die Übergabe und die daraus erzeugten Dateien auf den Datenträger
passen. Der Ablauf ohne isolierte Regionalphase bleibt im selben Prozess.

Im separaten Regionaltest betrug die Prozessspitze zuvor 935,6 MiB.
Im neuen Lauf erreichte der Importprozess 941,3 MiB und der Prozess
für Index und Archiv 739,8 MiB. Dieser Einzeltest zeigt keine Senkung
der Importspitze. Alle 2.184.701.296 Bytes vor dem Archivverzeichnis
und die drei Offsets stimmen überein. Das dekodierte Verzeichnis stimmt
nach Ausschluss von Laufzeiten und Cache-Signaturen überein.

Im Vollbuild mit gemeinsam vorgefilterten PBF-Dateien umfasste die
Übergabe 682.291.899 Bytes. Das Einlesen dauerte 1,874 s und zählt zu
`import_seconds`. Der Importprozess allein erreichte 807,9 MiB. Der
zweite Prozess belegte direkt nach dem Einlesen 502,7 MiB, nach dem
Indexaufbau 625,8 MiB und in der Spitze 745,8 MiB. Zuvor lagen die
entsprechenden Werte nach dem Indexaufbau bei 773,5 MiB und in der
Spitze bei 886,6 MiB. Die Phasenwerte des Prozessbaums enthalten
zusätzlich die zu diesem Zeitpunkt laufenden Elternprozesse.

| Vollbuild, vier Worker, Vierergruppen, Statistik | loc4 | splitreg4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 525,3 MiB | 527,3 MiB |
| Regionalphase, Prozessbaum | 939,1 MiB | 837,9 MiB |
| Flussgruppen, Prozessbaum | 914,1 MiB | 868,5 MiB |
| Katalogaufbau, Prozessbaum | 692,9 MiB | 645,6 MiB |
| Gesamtspitze | 939,1 MiB | 868,5 MiB |
| Laufzeit ab Shell-Aufruf | 1.705,8 s | 1.705,9 s |

Die höchste Stichprobe lag in Gruppe 259. Die Donau (Q1653) lief in
einer eigenen Welle. Im Flussprozess lag der höchste protokollierte
RSS-Wert beim Messpunkt `side_features_prepared` mit 671,6 MiB. Das
bestimmt den Zeitpunkt, aber noch nicht die verursachende Allokation.
Die Prozessbaumwerte stammen aus Einzelmessungen im Abstand von rund
200 ms. Die Schwankungen der Flussgruppen und des Katalogs lassen sich
der Prozessaufteilung nicht eindeutig zuordnen. Das Ziel von 500 MiB
bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber loc4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. CLI-Statistik
und Bericht stimmen überein, alle retained_after-Zähler sind null.

## Donau und die Prüfung von Gewässerenden

Die Prüfung auf einen gemeinsamen übergeordneten Fluss liest Knoten,
Weggeometrien und Tags direkt aus dem importierten Datensatz. Zuvor
kopierte sie für jeden Aufruf sämtliche Wege und baute zusätzliche
Indizes für Knoten und Wege auf. Die Prüfung von Quell- und Mündungsflächen
nutzt dieselben vorhandenen Indizes. Sie verarbeitet passende Multipolygone
einzeln in Importreihenfolge. Auch ungetaggte Wege und unvollständige
Mitglieder bleiben für die Ring- und Kontaktprüfung zugänglich.

Im Einzeltest lief die Modellphase nur für Q1653 mit den PBF-Dateien
für Bayern und Österreich. Die Werte zeigen den RSS des Flussprozesses
in MiB. Bei wiederholten Messpunkten zählt der höchste Wert.

| Messpunkt | Vorher | Mit direktem Zugriff |
| --- | ---: | ---: |
| Bisherige Spitze vor Aufbau des Graphzustands | 334,6 | 216,3 |
| Kanal-Kandidaten vorbereitet | 516,8 | 501,5 |
| Vor dem nächsten Kanal-Snapshot | 682,2 | 528,5 |
| Seitliche Gewässermerkmale vorbereitet | 709,0 | 584,0 |
| Spitze über die gesamte Modellphase | 713,0 | 662,1 |

Der Messpunkt `side_features_prepared` erfasst auch Speicher, der schon
vor dieser Phase belegt war. Die neue Spitze ist erstmals bei `finalize`
nach `branches` sichtbar. Die drei Ausgabedateien für den Fluss (JSON,
GeoJSON und SVG) sind bytegleich. Im internen Build-Zustand unterscheiden
sich Laufzeitdaten, die Signatur und der Hash des Datensatzes.

Im Vollbuild mit vier Workern, Vierergruppen und Statistik sank die
vom Betriebssystem erfasste Spitze des Donau-Prozesses von 722,9 auf
663,6 MiB (−8,2 %). Der frühere Wert von 671,6 MiB war der höchste
momentane RSS an einem Messpunkt. Die kurzzeitige Spitze zwischen
`branches` und `finalize` ist im Feld `peak_rss_kib` sichtbar.

| Prozessbaum, Stichproben alle rund 200 ms | splitreg4 | danu4 |
| --- | ---: | ---: |
| Gebietsgrenzen | 527,3 MiB | 519,1 MiB |
| Regionalphase | 837,9 MiB | 862,7 MiB |
| Flussgruppen | 868,5 MiB | 839,5 MiB |
| Katalogaufbau | 645,6 MiB | 645,5 MiB |
| Gesamtspitze | 868,5 MiB | 862,7 MiB |
| Laufzeit ab Shell-Aufruf | 1.705,9 s | 1.693,3 s |

Die höchste Stichprobe lag diesmal beim Regionalimport nach 83,2 s.
Diese Phase läuft vor der geänderten Prüfung. Bei nur einem Vergleichslauf
lässt sich aus der Differenz der Gesamtspitzen kein stabiler Gewinn
ableiten. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Im Vergleich zu splitreg4 unterscheiden sich ausschließlich
die Zeitstempel in Impressum und Statistik. Die strukturelle QA und die
39.436 Statuswerte sind gleich. Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten.

## Knoten-IDs während des isolierten Regionalimports

Bei einer Auswahl ohne geografische Begrenzung benötigen Gruppierung
und strukturelle QA nur den Existenztest für Knoten. Der Importprozess
liest die sortierte Koordinatendatei in Fenstern von je 65.536 Einträgen
und speichert pro ID eine 32-Bit-Differenz zum Blockanfang. Große
Abstände beginnen einen neuen Block. Nach der QA wird der ID-Index
freigegeben. Für die Übergabe an den räumlichen Index kopiert der
Importprozess die unveränderte Koordinatendatei direkt. Bei Auswahl mit
Bounding Box und bei einem Indexaufbau im selben Prozess bleiben die
kompakten Koordinaten verfügbar.

Der separate Test von `region-import` mit beiden Original-PBFs, ohne
gemeinsame PBF-Vorbereitung, ergab bei `regional_components_ready` einen
Rückgang des belegten Heaps von 467,0 auf 388,0 MiB. Die RSS-Spitze
des Prozesses sank von 838,8 auf 829,7 MiB. Die Koordinaten im
Katalog-Snapshot und in der Übergabe sowie die 39.436 serialisierten
Flussgruppen waren im Vorher-Nachher-Vergleich bytegleich.

Im Vollbuild mit gemeinsamer PBF-Vorbereitung sank die vom Betriebssystem
erfasste Spitze des Importprozesses von 806,4 auf 700,7 MiB. Die
Schätzung des Datenspeichers zählt weiterhin die vollständige Größe
der eingeblendeten Datei zuzüglich des ID-Index. Sie ist kein Maß für
die tatsächlich im RAM befindlichen Seiten.

| Prozessbaum, vier Worker und Vierergruppen mit Statistik | danu4 | idreg4 |
| --- | ---: | ---: |
| Gebietsgrenzen | 519,1 MiB | 527,4 MiB |
| Regionalimport mit Elternprozessen | 862,7 MiB | 751,8 MiB |
| Gesamte Regionalphase einschließlich Index und Archiv | 862,7 MiB | 797,1 MiB |
| Flussgruppen | 839,5 MiB | 870,4 MiB |
| Katalogaufbau | 645,5 MiB | 623,5 MiB |
| Gesamtspitze | 862,7 MiB | 870,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.693,3 s | 1.688,0 s |

Die höchste Stichprobe lag nach 276,38 s in Gruppe 259 mit der Donau.
Davon entfielen 667,1 MiB auf den Flussprozess und 186,8 MiB auf den
Modellprozess. Im Donau-Prozess stieg die vom Betriebssystem erfasste
Spitze zwischen `branches` und `finalize` auf 667,2 MiB (zuvor 663,6 MiB).
Die Stichproben im Abstand von rund 200 ms zeigen für den Gesamtbuild
keine Einsparung. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber danu4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Modellabschluss, Qualitätsprüfung und GeoJSON der Donau

Vor der abschließenden Endpunktprüfung ermittelt der native Build die
Anzahl der Knoten und Kanten sowie gegebenenfalls den Mündungsweg.
Anschließend gibt er den vollständigen Graphen frei. Die Prüfung von
Quelle und Mündung übernimmt nur Wege mit Kontakt zum jeweiligen
Endpunkt. Hauptwege bleiben für die Suche nach einer Wasserfläche
erhalten. Der Relationsindex entsteht aus den zugehörigen Mitgliedern.
Die Quellprüfung liest die Tags der Kandidaten direkt aus dem Import.

Die Modell-QA nutzt den vorhandenen Knotenindex und leiht sich
Weggeometrien und Tags für die Dauer der Prüfung. Auch die native
GeoJSON-Ausgabe liest ausgewählte Koordinaten direkt aus dem Index.
Hauptlauf und fertige Geometriesammlung werden beim Zusammenbau der
Ausgabe verschoben. Damit entfällt das erneute Kopieren des JSON-Baums.

Der Einzeltest für Q1653 nutzte dieselben PBF-Dateien für Bayern und
Österreich. Die folgende Tabelle zeigt die bis zum jeweiligen Messpunkt
erreichte RSS-Spitze des Flussprozesses. Für die Kontrollmessung lief das
vorherige Release-Programm ohne parallele Kompilierung. Messungen mit
gleichzeitigem Compiler zeigten stark schwankende RSS-Werte.

| Messpunkt | Vorher | Nachher |
| --- | ---: | ---: |
| Nach den Seitenarmen | 592,2 MiB | 589,5 MiB |
| Nach Modellabschluss | 666,9 MiB | 590,6 MiB |
| Nach Modell-QA | 666,9 MiB | 591,9 MiB |
| Nach GeoJSON | 666,9 MiB | 608,8 MiB |

Zwischen `branches` und `finalize_graph_released` sank der belegte Heap
von 151,8 auf 104,6 MiB. Bei einer Zwischenversion mit vorgezogener
Graphfreigabe und optimierter Endpunkt- und Quellprüfung stieg die
RSS-Spitze in der QA auf 659,8 und beim Export auf 722,7 MiB. Erst
die zusätzlichen Änderungen an beiden Schritten senkten die gesamte
Spitze im Einzeltest. JSON, GeoJSON und SVG waren bytegleich.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | idreg4 | fin4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 527,4 MiB | 522,0 MiB |
| Regionalphase, Prozessbaum | 797,1 MiB | 792,6 MiB |
| Donau, nur Flussprozess | 667,2 MiB | 617,2 MiB |
| Flussgruppen, Prozessbaum | 870,4 MiB | 821,1 MiB |
| Katalogaufbau, Prozessbaum | 623,5 MiB | 643,1 MiB |
| Gesamtspitze | 870,4 MiB | 821,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.688,0 s | 1.671,0 s |

Die höchste Prozessbaum-Stichprobe lag nach 276,28 s in Gruppe 259
mit der Donau. Die Stichproben liegen rund 200 ms auseinander. Im
Donau-Prozess stieg die bisherige RSS-Spitze zwischen `branches` und
`finalize` von 598,3 auf 598,6 MiB. Die 617,2 MiB wurden beim
GeoJSON-Export erreicht. Im Einzeltest stieg der belegte Heap zwischen
`side_edges_ready` und `side_graph_ready` von 165,1 auf 259,2 MiB.
Dort lohnt sich die nächste Untersuchung. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber idreg4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Kompakte Nachbarlisten im Seitenarmgraphen

Der gerichtete Graph verwendet eine gemeinsame Tabelle für Vorgänger
und Nachfolger. Pro Richtung steht ein einzelner Nachbar direkt im
Knoteneintrag. Erst ab dem zweiten Nachbarn wird eine Liste angelegt.
Beim Entfernen von Kanten wird sie wieder freigegeben, sobald nur noch
ein Nachbar bleibt. Die Einfügereihenfolge bleibt auch bei gedrehten
Kanalkanten erhalten. Die Transferberechnung nutzt dieselbe Graphstruktur.

Der native Build liest die ursprünglichen Kanten und ihre Weg-IDs direkt
aus dem Hauptgraphen. Die separate Schnittstelle kann weiterhin eine
eigene Kantenliste liefern. Beide Wege verwenden dieselbe Validierung.

| Einzeltest Q1653, belegter Heap | fin4 | links4 |
| --- | ---: | ---: |
| Nach Transfers | 142,2 MiB | 142,2 MiB |
| Vor Aufbau des Seitenarmgraphen | 165,1 MiB | 142,3 MiB |
| Nach Aufbau des Seitenarmgraphen | 259,2 MiB | 209,9 MiB |
| Nach Kanalausrichtung | 236,4 MiB | 209,9 MiB |
| Nach Abschluss des Seitennetzes | 142,5 MiB | 142,5 MiB |

Der zusätzliche Heap zwischen Transfers und fertigem Graphen sank
von 117,0 auf 67,7 MiB. Davon entfallen rund 22,8 MiB auf die vermiedene
Kantenkopie und 26,5 MiB auf die kompaktere Graphstruktur. Die RSS-Spitze
des Donau-Prozesses im Einzeltest sank von 608,8 auf 572,7 MiB. JSON,
GeoJSON und SVG waren bytegleich.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | fin4 | links4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 522,0 MiB | 528,2 MiB |
| Regionalphase, Prozessbaum | 792,6 MiB | 795,0 MiB |
| Donau, nur Flussprozess | 617,2 MiB | 574,5 MiB |
| Flussgruppen, Prozessbaum | 821,1 MiB | 771,5 MiB |
| Katalogaufbau, Prozessbaum | 643,1 MiB | 645,8 MiB |
| Gesamtspitze | 821,1 MiB | 795,0 MiB |
| Laufzeit ab Shell-Aufruf | 1.671,0 s | 1.645,2 s |

Die höchste Stichprobe im Abstand von rund 200 ms lag nach 132,62 s
beim Aufbau des Regionalarchivs. Der Regionalindex sowie die Wege und
Relationen der regionalen Auswahl bleiben bis zum Ende der Archivschleife
im Speicher. Als Nächstes lohnt die Prüfung, welche Daten früher
freigegeben oder dateibasiert gelesen werden können. Das Ziel von
500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber fin4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Gemeinsame Präfixe im regionalen Knoten-Weg-Index

Die Auswahl eines Flusses kann auch spät im Archivaufbau auf zuvor
verwendete Wege zugreifen. Der Index bleibt deshalb für alle Auswahlen
verfügbar. Nach Sortierung und Deduplizierung fasst der Build die oberen
24 Bits benachbarter 64-Bit-Einträge mit identischem Präfix zusammen.
Ein Blockverzeichnis enthält das Präfix und den Beginn des Blocks.
Pro Eintrag bleiben fünf Bytes für die unteren Bits der Knotendifferenz
und die Position des Wegs. Das Umschreiben erfolgt in derselben Datei.
Die Reihenfolge der Wege an einer Verzweigung bleibt erhalten.

Bei dünn besetzten Blöcken wird die Größe des Verzeichnisses gegen die
Ersparnis abgewogen. Benötigt die Wegposition mehr als 40 Bits oder ist
das Verzeichnis zu groß, bleibt die 64-Bit-Darstellung erhalten. Für noch
größere ID-Abstände gibt es weiterhin das Format mit zwei 64-Bit-Werten.

Für Bayern und Österreich verteilen sich 11.352.544 eindeutige Paare
auf 13.483 Blöcke. Der Index einschließlich Weg-IDs und Verzeichnis
schrumpfte von 98.469.208 auf 64.627.304 Bytes (−34,4 %). Die separate
Regionalmessung ergab bytegleiche Auswahlen, gemeinsame Datensätze und
Koordinaten. Beim Vergleich der Verzeichnisse wurden Laufzeiten und
Cache-Schlüssel ausgenommen. Die RSS-Werte dieses Einzelvergleichs sind
wegen einer parallel zur Referenz laufenden Kompilierung nur eingeschränkt
vergleichbar. Maßgeblich für die Prozessspitzen sind die Vollbuilds.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | links4 | prefix4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 528,2 MiB | 529,7 MiB |
| Index und Archiv, Einzelprozess | 745,1 MiB | 716,8 MiB |
| Regionalphase, Prozessbaum | 795,0 MiB | 769,3 MiB |
| Flussgruppen, Prozessbaum | 771,5 MiB | 767,7 MiB |
| Katalogaufbau, Prozessbaum | 645,8 MiB | 647,2 MiB |
| Gesamtspitze | 795,0 MiB | 769,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.645,2 s | 1.646,2 s |

Die höchste Stichprobe lag nach 162,96 s beim Archivaufbau. Mit nur
1,6 MiB Abstand zur höchsten Flussgruppe und rund 200 ms zwischen den
Stichproben können beide Phasen die nächste Gesamtspitze bestimmen.
Bei der Donau stieg der RSS zwischen `side_graph_ready` und
`side_orientation_done` von 434,7 auf 503,1 MiB. Bei der Kanalausrichtung
wird der Hauptgraph kopiert. Der Anteil dieser Kopie am Anstieg ist noch
zu messen. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber links4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Kanalausrichtung mit gemeinsamem Hauptgraphen

Die Kanalausrichtung liest den unveränderten Hauptgraphen und hält
pro Kandidat nur Verweise auf die zugehörigen Kanten, die Weg-IDs und
die Einfügereihenfolge. Gemeinsame Kanten behalten alle ursprünglichen
Weg-IDs. Bei der Pfadauswahl werden nur Richtungsangaben zwischen
Knoten des Teilgraphen übernommen. Die Prüfung der Kanalenden sucht
weiterhin im vollständigen Graphen nach Anschlüssen.

Der native Modellstart prüft die Topologie und Richtungsangaben bereits
für den gesamten Graphen. Die separate Schnittstelle validiert den
gelieferten Graphen einmal vor der Kanalauswahl. Ein Regressionstest
deckt eine gemeinsame Kante, den unveränderten Hauptlauf und ungültige
Richtungsangaben außerhalb des Kanals ab.

| Einzeltest Q1653 | Vorher | Nachher |
| --- | ---: | ---: |
| Heap nach Ermittlung der Kanalkandidaten | 210,0 MiB | 210,0 MiB |
| Heap vor dem ersten Kanal-Snapshot | 258,9 MiB | 210,0 MiB |
| RSS nach Kanalausrichtung | 495,9 MiB | 450,5 MiB |
| RSS-Spitze des Flussprozesses | 572,7 MiB | 538,3 MiB |

Die drei Flussdateien JSON, GeoJSON und SVG waren bytegleich.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | prefix4 | canview4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 529,7 MiB | 521,7 MiB |
| Index und Archiv, Einzelprozess | 716,8 MiB | 715,2 MiB |
| Regionalphase, Prozessbaum | 769,3 MiB | 739,7 MiB |
| Donau nach Kanalausrichtung, Einzelprozess | 503,1 MiB | 460,2 MiB |
| Donau, Spitze des Einzelprozesses | 581,4 MiB | 544,8 MiB |
| Flussgruppen, Prozessbaum | 767,7 MiB | 734,2 MiB |
| Katalogaufbau, Prozessbaum | 647,2 MiB | 649,2 MiB |
| Gesamtspitze | 769,3 MiB | 739,7 MiB |
| Laufzeit ab Shell-Aufruf | 1.646,2 s | 1.634,9 s |

Die höchste Stichprobe lag nach 152,78 s beim Regionalarchiv, vor der
Kanalausrichtung. Der Rückgang der Gesamtspitze entstand überwiegend
durch niedrigere RSS-Werte der Elternprozesse zu diesem Zeitpunkt.
Die Prozessbaumwerte wurden im Abstand von rund 200 ms erfasst.
Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber prefix4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Verlustfreie Differenzkodierung der regionalen Koordinaten

Für große sortierte Koordinatendateien liest der Prozess jeweils bis zu
65.536 Knoten und bildet darin Blöcke von höchstens 256 Einträgen.
Ein Block speichert die erste Knoten-ID sowie die kleinste Länge und
Breite in Einheiten von 10⁻⁷ Grad. Jede Zeile enthält die ID-Differenz
in 16 Bit und zwei Koordinatendifferenzen in je 20 Bit. Passt eine
Differenz nicht, beginnt ein neuer Block. Die Suche ermittelt zunächst
den Block und dann die Knoten-ID innerhalb des Blocks.

Die Umrechnung in ganzzahlige Koordinaten muss für jeden Wert beim
Rückrechnen das ursprüngliche Bitmuster ergeben. Andernfalls bleiben
die Originalkoordinaten verfügbar. Bei zu vielen verstreuten Punkten
begrenzt der Build die Kapazität des Blockverzeichnisses und verwendet
die bisherige gepackte Tabelle. Die Übergabe zwischen Prozessen und die
Reihenfolge der Knoten bleiben unverändert.

Für 10.676.182 Knoten aus Bayern und Österreich sank der Platzbedarf
einschließlich reservierter Verzeichniseinträge von 129.162.760 auf
87.316.186 Bytes (123,2 auf 83,3 MiB). Das entspricht einer Einsparung
von 39,9 MiB oder 32,4 %. Beim separaten Vergleich mit dem Regionalarchiv
von prefix4 waren die Auswahlen, gemeinsamen Datensätze und Koordinaten
bytegleich. Im Verzeichnisvergleich wurden Laufzeiten und Cache-Schlüssel
ausgenommen. Für die RSS-Spitzen zählen die Vollbuilds, da beim separaten
Lauf gleichzeitig kompiliert wurde.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | canview4 | delta4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 521,7 MiB | 524,3 MiB |
| Regionalimport, Prozessbaum | 733,7 MiB | 733,7 MiB |
| Index und Archiv, Einzelprozess | 715,2 MiB | 671,7 MiB |
| Flussgruppen, Prozessbaum | 734,2 MiB | 716,5 MiB |
| Katalogaufbau, Prozessbaum | 649,2 MiB | 637,6 MiB |
| Gesamtspitze | 739,7 MiB | 733,7 MiB |
| Laufzeit ab Shell-Aufruf | 1.634,9 s | 1.639,9 s |

Die höchste Stichprobe lag nach 84,43 s im vorgelagerten Regionalimport.
Die Messungen im Abstand von rund 200 ms zeigen dort keine Veränderung.
Für dessen temporären ID-Index ergab eine Zählung mit 16-Bit-Differenzen
144.949 Blöcke. Bei passender Verzeichnisgröße wären rund 19 MiB weniger
Speicher für den Index möglich. Die Auswirkung auf die Prozessspitze
ist noch zu messen. Das Ziel von 500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber canview4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Variable Breite des temporären Knoten-ID-Index

Der isolierte Import ohne geografische Begrenzung zählt in einem
zusätzlichen Durchlauf die benötigten Blöcke für 16- und 32-Bit-Differenzen.
Er liest jeweils bis zu 65.536 Knoten aus der sortierten Koordinatendatei.
Der Vergleich berücksichtigt Zeilen und Blockverzeichnis. Nur die kleinere
Variante wird angelegt, bei Gleichstand bleibt es bei 32 Bit. Die Prüfung
der Knoten-IDs verwendet weiterhin die vollständige 64-Bit-Basis jedes
Blocks. Nach der strukturellen QA wird der Index freigegeben.

Für Bayern und Österreich fiel die Wahl auf 16 Bit. Für 10.676.182
Knoten und 144.949 Blöcke belegt der Index einschließlich Verzeichnis
23.671.548 statt 43.753.304 Bytes (22,6 statt 41,7 MiB). Beim separaten
Importtest sank der belegte Heap nach der Gruppierung von 388,0 auf
368,3 MiB. Koordinaten und serialisierte Flussgruppen waren bytegleich.
Die Referenz dieses Einzeltests lief parallel zur Kompilierung. Für
den RSS-Vergleich dienen daher die Vollbuilds.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | delta4 | id16full |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 524,3 MiB | 524,3 MiB |
| Regionalimport, Einzelprozess laut Betriebssystem | 704,1 MiB | 704,5 MiB |
| Index und Archiv, Einzelprozess | 671,7 MiB | 676,0 MiB |
| Flussgruppen, Prozessbaum | 716,5 MiB | 737,5 MiB |
| Katalogaufbau, Prozessbaum | 637,6 MiB | 577,7 MiB |
| Gesamtspitze, Prozessbaum | 733,7 MiB | 761,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.639,9 s | 1.641,6 s |

Beide höchsten Stichproben lagen im Regionalimport. Bei der Messung
alle rund 200 ms entfielen auf den Importprozess in diesen Stichproben
675,4 bzw. 703,0 MiB. Das erklärt den Unterschied der Gesamtwerte
weitgehend. Die vom Betriebssystem erfassten Prozessspitzen blieben
nahezu gleich. Eine Senkung der Gesamtspitze ist damit nicht belegt.
Das Ziel von 500 MiB bleibt offen.

Der Import sammelt die ursprüngliche Reihenfolge der Knoten in
`DatasetOrder.nodes` und verwirft sie im Archivpfad vor der Gruppierung.
Die 10.676.182 IDs belegen ohne Kapazitätsreserve rund 81,5 MiB.
Der Einfluss auf die spätere Spitze ist noch zu prüfen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber delta4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

### Regionalimport ohne ursprüngliche Knotenreihenfolge

Der Archivimport und der separate Katalogimport ohne Snapshot verwenden
`ImportMode::Regional`. Sie behalten Koordinaten, Tags, Tagreihenfolge und
die Reihenfolge der Wege und Relationen. Für `DatasetOrder.nodes` wird
kein Speicher reserviert. Der vollständige Worker-Import, der Grenzimport
und der Regionalimport ohne Archiv behalten die Knotenreihenfolge.
Ein Test mit zwei überlappenden Eingaben prüft die leere Liste mit
Kapazität null und vergleicht alle übrigen Daten mit dem Vollimport.

Im isolierten Import von Bayern und Österreich waren die Koordinaten und
die serialisierten Flussgruppen bytegleich. Direkt nach dem PBF-Import
sank der RSS von 728,0 auf 679,5 MiB, die Prozessspitze von 849,7 auf
840,4 MiB. Dieser Test liest die Originalextrakte. Im Vollbuild verwendet
der Regionalimport die bereits gefilterten gemeinsamen Eingaben.

| Vollbuild, vier Worker und Vierergruppen mit Statistik | id16full | noorder4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 524,3 MiB | 527,0 MiB |
| Regionalimport, Einzelprozess laut Betriebssystem | 704,5 MiB | 686,7 MiB |
| Index und Archiv, Einzelprozess | 676,0 MiB | 675,9 MiB |
| Flussgruppen, Prozessbaum | 737,5 MiB | 727,0 MiB |
| Katalogaufbau, Prozessbaum | 577,7 MiB | 642,7 MiB |
| Gesamtspitze, Prozessbaum | 761,4 MiB | 743,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.641,6 s | 1.636,7 s |

Die Liste entfällt vollständig. Zuvor wurde sie bereits vor der
Gruppierung freigegeben. Daher lassen sich ihre 81,5 MiB Nutzdaten
nicht direkt von der Gesamtspitze abziehen. Die höchste Stichprobe
lag erneut im Regionalimport. Vom Ende des PBF-Imports bis zur fertigen
Komponentenbildung stieg der RSS des Importprozesses von 563,0 auf
681,5 MiB. Hier sollten als Nächstes residente Dateiseiten der
Wegknoten und die temporären Daten der Gruppierung getrennt gemessen
werden. Die Gesamtspitze lag in diesem Lauf rund 18 MiB niedriger.
Die Schwankung beim Katalogaufbau trotz Verwendung des Snapshots zeigt,
wie vorsichtig einzelne Messungen zu bewerten sind. Das Ziel von
500 MiB bleibt offen.

Alle 337.660 Dateien stimmen mit den Größen und Prüfsummen im Bericht
überein. Gegenüber id16full änderten sich nur die Zeitstempel in Impressum
und Statistik. Strukturelle QA und alle 39.436 Statuswerte blieben gleich.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

### Speicher während der Gruppierung gleichnamiger Wege

Der isolierte Schritt `region-import` verwendet dieselben vorgefilterten
Eingaben für Bayern und Österreich wie der Vollbuild. Vier zusätzliche
Messpunkte in `raw::groups_with_trace` grenzen die Phasen ein.
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` aktiviert die Messungen,
`FLUSSDIAGRAMME_TRACE_HEAP=1` ergänzt unter macOS die Heap-Werte.

| Messpunkt im Release ohne probeweises Einlesen | RSS in MiB | Belegter Heap in MiB |
| --- | ---: | ---: |
| Nach PBF-Import | 563,3 | 334,5 |
| Nach Gruppierung der Relationen | 575,5 | 336,7 |
| Nach Klassifikation der Wege | 575,8 | 352,2 |
| Nach Freigabe der sortierten IDs und der Relationszuordnung | 575,8 | 342,5 |
| Nach Verbindung gleichnamiger Wege | 660,4 | 343,6 |
| Nach Aufbau der Gruppen und der Zuordnung Weg zu Fluss | 683,1 | 364,6 |
| Nach Verarbeitung und Freigabe der Gruppen | 485,9 | 351,7 |

Beim Verbinden gleichnamiger Wege stieg der RSS um 84,6 MiB und der
belegte Heap netto um 1,1 MiB. Der anschließende Aufbau der Gruppen
und Zuordnungen benötigte weitere 21,0 MiB auf dem Heap. Messpunkte
an Phasengrenzen erfassen keine kurzlebigen Heap-Spitzen dazwischen.

Für die Kontrollläufe las ein separates Messprogramm im Importprozess
pro Abbildung der Wegknoten jeweils ein Byte jeder Speicherseite.
Es zählte die 90 Abbildungen über ihre Startadressen nur einmal.
Auf Seitengröße gerundet umfassen sie 90,3 MiB. Jeder Lauf führte
diesen Zugriff an genau einem Messpunkt aus. Gemessen wurde die
RSS-Differenz unmittelbar vor und nach dem Zugriff.

Direkt nach dem Import betrug der Zuwachs 90,3 MiB. Ohne parallele
Kompilierung waren es nach der Gruppierung der Relationen und direkt
vor der Komponentenbildung jeweils 79,6 MiB, danach nur noch 2,2 MiB.
Der belegte Heap blieb beim Zugriff konstant. Die Differenz von rund
77 MiB spricht für einen großen Anteil der Wegknoten am RSS-Anstieg.
Sie ist eine Näherung, da das System gleichzeitig Seiten freigeben kann.
Während der Kompilierung schwankte der Zuwachs nach den Relationen
bis auf 20,5 MiB. Das Release enthält nur die Messpunkte.

Koordinaten und serialisierte Gruppen waren in allen zehn Vergleichen
mit dem unveränderten Import bytegleich. Die Prozessspitze lag im
Referenzlauf bei 681,2 MiB, mit den Messpunkten bei 683,2 MiB.
Die Messung allein reduziert den Speicherbedarf nicht. Als nächsten
Versuch bietet sich an, die Knotenlisten für die Komponentenbildung
über begrenzte Lesepuffer einzulesen und die Laufzeit bei Zugriffen
in Namensreihenfolge zu prüfen.

### Begrenzter Lesepuffer für gleichnamige Wege

Auf Unix liest `named_components` die Knotenlisten dateibasierter Wege
positionsbezogen in einen einzigen 4-KiB-Puffer. Pro Durchgang passen
512 IDs hinein. Die Verarbeitung längerer Wege setzt beim nächsten
Abschnitt fort. Die Reihenfolge der Wege und ihrer Knoten bleibt erhalten.
Falls ein Lesezugriff fehlschlägt, liefert die unveränderte Abbildung
den Rest ab dem ersten unverarbeiteten Abschnitt. Wege auf dem Heap
und Systeme ohne Unix-Dateizugriffe verwenden weiter die vorhandenen
Slices.

Die Blöcke eines Imports teilen sich unter Unix eine anonyme Datei.
Jeder Block erhält einen eigenen, ab 64-KiB-Grenzen ausgerichteten
Bereich. Nach dem Schreiben ändern sich die abgebildeten Bytes nicht.
Der letzte Verweis auf einen Block gibt dessen Abbildung frei. Die
gemeinsame Datei bleibt bis zum letzten Verweis auf den gesamten
Bestand erhalten. Andere Verarbeitungsschritte können die Abbildungen
weiterhin direkt verwenden.

Drei Läufe pro Variante mit denselben vorgefilterten PBF-Eingaben für
Bayern und Österreich, in der Reihenfolge alt, neu, neu, alt, alt, neu.
Die Werte sind Mediane des isolierten Schritts `region-import` auf macOS.

| Messpunkt | Bisher | Mit Puffer |
| --- | ---: | ---: |
| RSS vor Komponentenbildung | 574,1 MiB | 574,4 MiB |
| RSS nach Komponentenbildung | 658,7 MiB | 581,5 MiB |
| RSS nach Aufbau der Gruppen und Zuordnungen | 681,4 MiB | 603,6 MiB |
| RSS-Spitze des Importprozesses | 681,8 MiB | 620,2 MiB |
| Dauer der Komponentenbildung | 0,208 s | 0,294 s |
| Gruppierung bis Freigabe einschließlich Auswahl und Snapshot-Abschluss | 2,077 s | 2,164 s |
| Gesamtdauer des isolierten Imports | 14,608 s | 14,597 s |

Die Prozessspitzen lagen zuvor zwischen 644,9 und 683,5 MiB, danach
zwischen 620,0 und 620,7 MiB. Die neue Spitze entstand zwischen dem
Start der strukturellen QA und der fertigen Modellkonfiguration.
Die zusätzliche Lesezeit von rund 86 ms liegt innerhalb der Schwankung
der Gesamtlaufzeit. In allen sechs Läufen stimmten Koordinaten und
serialisierte Flussgruppen bytegenau mit der Referenz überein.
Der Einfluss auf die Spitze des gesamten Prozessbaums im Vollbuild
bleibt zu messen.

### Importspitze zwischen struktureller QA und Archivierung

Die zusätzlichen Messpunkte verwenden die vorhandenen Schalter
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` und auf macOS
`FLUSSDIAGRAMME_TRACE_HEAP=1`. Das Protokoll unterscheidet beim Aufbau
des Archivs über `kind` die Wege und die Relationen. Die Messungen
verändern die Lebensdauer der geprüften Daten nicht.

Drei isolierte Importe der gemeinsamen Eingaben für Bayern und Österreich
liefen mit den vollständigen Messpunkten parallel zur Flussverarbeitung
des Vollbuilds. Die Tabelle zeigt pro Messpunkt die Mediane des
Importprozesses. Die RSS-Spitzen der Läufe lagen zwischen 619,6 und
625,0 MiB. Koordinaten und Flussgruppen waren bei allen drei Läufen und
den drei Vorversuchen bytegleich mit der Referenz.

| Messpunkt | RSS in MiB | Belegter Heap in MiB |
| --- | ---: | ---: |
| Nach Freigabe der Flussgruppen | 485,6 | 351,7 |
| Eingaben der strukturellen QA vorbereitet | 543,3 | 411,4 |
| Wegindex der QA aufgebaut | 602,9 | 445,4 |
| Anschlussmöglichkeiten ermittelt | 605,8 | 452,2 |
| 1.643 Befunde vor der JSON-Ausgabe | 611,5 | 457,9 |
| QA beendet, Ergebnis bleibt erhalten | 616,8 | 357,4 |
| Knotenindex freigegeben | 616,8 | 327,1 |
| Verzeichnis der Wegdatensätze sortiert | 624,0 | 343,5 |
| Wegdatensätze geschrieben | 484,1 | 222,8 |
| Archivierung abgeschlossen | 484,1 | 221,5 |

Die QA übernimmt Knotenlisten und Tags per Referenz. Für die 956.107
Wege legt sie trotzdem einen Vektor mit 53.541.992 Bytes (51,1 MiB)
und eine zweite Hash-Tabelle mit Platz für 1.835.008 Einträge an.
Beim Aufbau der Tabelle wächst der belegte Heap um 34,0 MiB.
Nach QA und Freigabe des Knotenindex sinkt der belegte Heap gegenüber
dem Messpunkt vor der JSON-Ausgabe um 130,8 MiB. Der RSS bleibt hoch.
Eine Freigabe im Programm gibt also nicht sofort alle Seiten an das
Betriebssystem zurück.

Das Verzeichnis für 675.742 Wege reserviert 16 MiB. Direkt nach dem
Sortieren liegt der RSS bereits 0,1 MiB unter dem Median der Spitzen
von 624,1 MiB. Die Messung grenzt die Spitze auf den Übergang zur
Archivierung ein. Um die vorherige Belegung zu senken, bietet sich
für die QA ein direkter Zugriff auf die vorhandene Wegtabelle mit
Iteration in der gespeicherten Reihenfolge an. Der eigenständige
JSON-Aufruf muss weiterhin doppelte IDs erkennen.

### Vollbuild mit begrenztem Lesepuffer (buffer4)

Bayern und Österreich mit vier Workern, Vierergruppen und Statistik.
Der Vollbuild verwendete das Release mit Lesepuffer. Die zusätzlichen
QA-Messpunkte liefen in einer separat kompilierten Diagnoseversion.

| Messwert | noorder4 | buffer4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 527,0 MiB | 495,0 MiB |
| Regionalimport, Einzelprozess laut Betriebssystem | 686,7 MiB | 626,4 MiB |
| Regionalimport, Prozessbaum | 743,3 MiB | 668,3 MiB |
| Index und Archiv, Einzelprozess | 675,9 MiB | 673,1 MiB |
| Regionalphase einschließlich Index und Archiv, Prozessbaum | 743,3 MiB | 707,8 MiB |
| Flussgruppen, Prozessbaum | 727,0 MiB | 737,3 MiB |
| Katalogaufbau, Prozessbaum | 642,7 MiB | 641,9 MiB |
| Gesamtspitze, Prozessbaum | 743,3 MiB | 737,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.636,7 s | 1.698,7 s |

Die höchste Stichprobe nach 275,77 s entfiel auf Gruppe 259 mit der
Donau (Q1653). Der Flussprozess belegte 542,0 MiB, der Modellprozess
180,2 MiB und die übrigen Prozesse zusammen 15,1 MiB. Die Donau lief
in einer eigenen Welle. Die Diagnosekompilierung, die isolierten Importe
und Tests begannen erst nach dieser Stichprobe und liefen parallel zu
späteren Flussgruppen. Sie gehören nicht zum gemessenen Prozessbaum,
können aber Laufzeit und Speicherdruck beeinflussen. Die 62 s Differenz
lassen sich dem Puffer daher nicht eindeutig zuordnen. Der Rückgang
der Importspitze um 60,3 MiB bestätigt die isolierten Messungen. Für
die Gesamtspitze sind 6 MiB Differenz bei rund 200 ms Abtastabstand
und wechselnden Spitzenphasen kein belastbarer Nachweis einer Senkung.

Alle 337.660 Dateien stimmen in Größe und Prüfsumme mit dem Bericht
überein. Gegenüber noorder4 änderten sich nur die Zeitstempel von
Impressum und Statistik. Strukturelle QA und alle 39.436 Statuswerte
sind gleich. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in
`retained_after` sind null.

### Strukturelle QA mit der vorhandenen Wegtabelle

Für importierte Daten nimmt die QA die Weg-IDs in der gespeicherten
Reihenfolge und schlägt jeden Weg direkt in `data.ways` nach. Die Suche
nach Fortsetzungen erhält nur vorübergehende Referenzen auf Knoten und
Tags. Auch bei den Einzelprüfungen wird die vorhandene Tabelle genutzt.
Der separate JSON-Aufruf baut weiterhin seinen eigenen Index auf und
weist doppelte Weg-IDs zurück. Beide Aufrufe verwenden dieselben Regeln.

Für den Vergleich liefen sechs isolierte Importe der vorgefilterten
Eingaben für Bayern und Österreich in der Reihenfolge alt, neu, neu,
alt, alt, neu. Angegeben sind die Mediane je Variante.

| Messpunkt | Vorher | Direkter Zugriff |
| --- | ---: | ---: |
| Heap nach Vorbereitung der QA | 411,4 MiB | 360,3 MiB |
| Heap mit allen Befunden vor der JSON-Ausgabe | 457,9 MiB | 372,8 MiB |
| Heap nach der QA | 357,4 MiB | 357,4 MiB |
| RSS mit allen Befunden vor der JSON-Ausgabe | 589,3 MiB | 493,0 MiB |
| RSS nach Sortierung des Wegverzeichnisses | 602,0 MiB | 505,8 MiB |
| RSS-Spitze des Importprozesses | 602,0 MiB | 561,2 MiB |
| Dauer der strukturellen QA | 0,325 s | 0,311 s |
| Dauer des isolierten Imports | 14,834 s | 14,841 s |

In allen drei Paaren sank der belegte Heap vor der JSON-Ausgabe um
85,1 MiB. Bei den RSS-Spitzen war die Streuung größer. Die bisherigen
Läufe erreichten 599,0 bis 623,2 MiB, die neuen 559,7 bis 605,3 MiB.
In einem neuen Lauf lag die Spitze während der Gruppierung, in den
anderen beiden war sie bereits am Messpunkt nach dem PBF-Import erreicht.
Die Differenz der Mediane von 40,8 MiB gilt nur für den Importprozess.
Die Gesamtspitze des Vollbuilds mit der Donau wurde nicht neu gemessen.

Die 1.643 serialisierten QA-Befunde einschließlich ihrer Reihenfolge,
die Koordinaten und die Flussgruppen waren in allen sechs Läufen
bytegleich mit der Referenz.

### Donau – direkte Übergabe der Transfergraphen

Die native Modellberechnung übergibt Pfad, Entfernungen und
Iterationsreihenfolge als Rust-Datenstrukturen. Die frühere JSON-Anfrage,
ihre Kopie sowie die JSON-Zwischendarstellung der Graphen und der
Komponentenreihenfolge entfallen. Vorbereitung und Auswertung verwenden
dieselben Koordinaten und denselben Wegindex. Der Index enthält nur
Referenzen auf Knotenlisten und Tags der ausgewählten Wege. Die Relationen
werden einmal für beide Phasen aufbereitet. Der eigenständige Aufruf
`--transfers` akzeptiert weiterhin die beiden JSON-Schritte.

Die Messungen betreffen den Flussprozess für Q1653 mit den PBF-Eingaben
für Bayern und Österreich. Die Wiederholung lief ohne parallele Tests.
Die Dauer der Transferberechnung ist der Abstand zwischen den Messpunkten
`connections` und `transfers`.

| Messpunkt | Vorher | Direkt | Wiederholung |
| --- | ---: | ---: | ---: |
| RSS vor Transfers | 241,0 MiB | 241,2 MiB | 240,6 MiB |
| RSS nach Transfers | 376,3 MiB | 259,1 MiB | 258,1 MiB |
| Belegter Heap nach Transfers | 142,2 MiB | 142,2 MiB | 142,2 MiB |
| Vom Allocator reservierter Heap nach Transfers | 379,6 MiB | 247,6 MiB | 247,6 MiB |
| RSS nach Kanalausrichtung | 454,8 MiB | 319,2 MiB | 320,2 MiB |
| RSS-Spitze des Flussprozesses | 538,5 MiB | 392,2 MiB | 386,4 MiB |
| Dauer der Transferberechnung | 1,06 s | 0,78 s | 0,81 s |

Der belegte Heap nach der Berechnung war gleich groß. Der Allocator
hielt danach 132 MiB weniger Speicher vor. In beiden neuen Läufen
waren JSON, GeoJSON und SVG bytegleich mit der Referenz. Zusätzlich
stimmten 24 Vergleiche über den Worker und acht über die eigenständige
JSON-Schnittstelle mit der bisherigen Version überein. Das Ziel von
500 MiB gilt für den gesamten Prozessbaum. Die neuen Werte für den
einzelnen Flussprozess erlauben noch keine Aussage über die Spitze
des Vollbuilds.

### Vollbuild mit direktem Wegzugriff der QA und nativen Transfers (transfer4)

Bayern und Österreich mit vier Workern, Vierergruppen und Statistik.
Gegenüber buffer4 enthält dieser Lauf beide Änderungen. Die Messung
summiert den RSS des Prozessbaums etwa alle 200 ms. Die Spitzen einzelner
Rust-Prozesse stammen aus den Angaben des Betriebssystems.

| Messwert | buffer4 | transfer4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 495,0 MiB | 473,3 MiB |
| Regionalimport, Einzelprozess | 626,4 MiB | 610,7 MiB |
| Regionalimport, Prozessbaum | 668,3 MiB | 648,9 MiB |
| Index und Archiv, Einzelprozess | 673,1 MiB | 671,9 MiB |
| Regionalphase einschließlich Index und Archiv, Prozessbaum | 707,8 MiB | 706,2 MiB |
| Donau nach Transfers, Einzelprozess | 376,5 MiB | 263,9 MiB |
| Donau, Spitze des Flussprozesses | 542,7 MiB | 387,7 MiB |
| Flussgruppen, Prozessbaum | 737,3 MiB | 565,3 MiB |
| Katalogaufbau, Prozessbaum | 641,9 MiB | 651,9 MiB |
| Gesamtspitze, Prozessbaum | 737,3 MiB | 706,2 MiB |
| Laufzeit ab Shell-Aufruf | 1.698,7 s | 1.627,8 s |

Bei beiden Läufen erreichte die Flussverarbeitung ihren höchsten Wert
in Gruppe 259 mit der Donau. Zwischen den Messpunkten vor und nach der
Transferberechnung stieg der RSS des Flussprozesses um 16,5 statt
128,2 MiB. Die höchste Stichprobe des gesamten Builds verschob sich
zum Regionalarchiv. Nach 120,06 s entfielen 670,4 MiB der insgesamt
706,2 MiB auf den Regionalprozess. Die gemessene Gesamtspitze sank um
31,2 MiB. Zum Ziel von 500 MiB fehlen noch rund 206 MiB. Beim früheren
Lauf liefen parallel Diagnosearbeiten, daher lässt sich der Zeitgewinn
von rund 71 s nicht eindeutig den Änderungen zuschreiben.

Der RSS des Regionalprozesses stieg von 553,8 MiB zu Archivbeginn auf
626,6 MiB nach 1.000 und 669,6 MiB nach 2.000 Zielen. Nach 2.000 Zielen
waren bereits 363.585 Wege erfasst. Der Cache für Dateipositionen
belegte 933.408 Bytes, die Einträge waren auf 466.198 Bytes geschätzt.
Für den nächsten Vergleich sollten in diesem Abschnitt die Auswahl,
die Signaturberechnung und das Schreiben getrennt gemessen werden,
einschließlich Heap und residenter Seiten der dateibasierten Indizes.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber buffer4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Die strukturelle QA und alle 39.436 Statuswerte sind gleich.
39.434 Flüsse wurden ausgegeben. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

### Regionalarchiv – Speicherbedarf der ersten 2.000 Ziele

Die Messung verwendet die gemeinsamen vorgefilterten PBF-Eingaben für
Bayern und Österreich. Mit `FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1`,
`FLUSSDIAGRAMME_TRACE_HEAP=1` und `FLUSSDIAGRAMME_TRACE_ARCHIVE_TARGETS=2000`
geben vier Messpunkte pro Ziel RSS, bisherige Spitze und Heap aus.
Sie liegen vor der Auswahl, nach der Auswahl, nach der Signatur und
nach dem Schreiben einschließlich Aktualisierung des Verzeichnisses.
Beim letzten Messpunkt sind Teile der Auswahl noch im Gültigkeitsbereich.

Ein separater Diagnoselauf mit wiederhergestellter Eingabe des
Regionalindex erhöhte den RSS von 548,7 auf 665,3 MiB. Die Tabelle
summiert für jede Phase die Differenzen zwischen ihren Messpunkten
über 2.000 Ziele. Die Werte sind Nettodifferenzen des gesamten Prozesses.
Freigaben und verdrängte Seiten können negative Differenzen verursachen.

| Phase | RSS-Änderung | Dauer mit Messung |
| --- | ---: | ---: |
| Auswahl | +107,0 MiB | 4,70 s |
| Signaturberechnung | +8,5 MiB | 11,56 s |
| Schreiben und Verzeichnis | +1,2 MiB | 2,16 s |
| Zwischen den Zielen | 0,0 MiB | 0,64 s |

Die größten Anstiege bei der Auswahl entfielen auf Inn (Position 900,
43,4 MiB), Donau (1.034, 34,8 MiB) und Isar (47, 11,3 MiB). Beim
vollständigen Archivlauf lagen dieselben drei Flüsse vorn. Die Auswahl
der Donau erhöhte dort den RSS um 46,2 MiB. Bei diesem Lauf endete
parallel eine Kompilierung. Der RSS stieg insgesamt um 89,1 MiB,
davon 105,5 MiB während der Auswahl. In den übrigen Phasen sank er
insgesamt. Die Messwerte hängen vom Speicherdruck ab.

Im separaten Lauf stieg der belegte Heap von 348,6 auf 350,2 MiB,
der vom Allocator reservierte Heap von 406,6 auf 426,6 MiB. Diese
Werte an den Phasengrenzen erfassen keine kurzlebigen Allokationen
innerhalb der Auswahl. Sie lassen den RSS-Anstieg nicht vollständig
einer bestimmten Datenstruktur zuordnen.

Eine separate Diagnoseversion beendete die Archivierung an fünf
verschiedenen Positionen. Sie löste zuerst die Dateizuordnung des
Knoten-Weg-Index und danach die 88 Abbildungen der Knotenlisten.
Die übrigen Tabellen blieben erhalten. Diese Eingriffe sind im
regulären Programm nicht enthalten.

| Verarbeitete Ziele | RSS vor Freigabe | Rückgang Knoten-Weg-Index | Rückgang Weglisten |
| ---: | ---: | ---: | ---: |
| 0 | 548,5 MiB | 54,1 MiB | 89,2 MiB |
| 1.000 | 621,8 MiB | 54,1 MiB | 89,2 MiB |
| 2.000 | 664,8 MiB | 54,1 MiB | 89,2 MiB |
| 10.000 | 666,3 MiB | 54,1 MiB | 89,2 MiB |
| 39.000 | 540,9 MiB | 54,1 MiB | 89,0 MiB |

Beide Abbildungen belegen schon zu Beginn zusammen rund 143 MiB.
Der zusätzliche Anstieg bei großen Zielen ist davon getrennt zu
untersuchen. In `regional_subset::Index::select` bleiben temporäre
ID-Mengen für Hauptlauf, Überleitungen und Gebietsgrenzen bis zum
Funktionsende im Gültigkeitsbereich. Ein nächster Versuch sollte
ihre Lebensdauer vor dem Aufbau der endgültigen Knotenmenge verkürzen
und dabei die Iterationsreihenfolge prüfen.

Der Vergleich mit dem vorherigen Release ergab bytegleiche Archivdaten
bis zum Verzeichnis bei Offset 2.184.701.296. Im Verzeichnis änderten
sich Laufzeiten und Cache-Signaturen, in die die Prüfsumme des Workers
eingeht. Mit demselben Release waren bei ein- und ausgeschalteter
Detailmessung auch die Signaturen aller 39.436 Einträge gleich.
Nur die Laufzeiten unterschieden sich. Der Kontrolllauf ohne
Detailmessung erzeugte keine zusätzlichen Zielereignisse.

### Temporäre ID-Mengen bei der Flussauswahl früher freigeben

Die regionale Auswahl gibt nach jeder Erweiterungsrunde die bisherigen
Knoten vor der Berechnung der nächsten Runde frei. Nach der Prüfung der
Anschlüsse entfallen die Mengen für Hauptlauf und Nebenwege. Die Suche
nach Nachbarn von Überleitungen und Gebietsgrenzen verbraucht jeweils
die temporäre Wegmenge und verwirft die Knoten unmittelbar nach der
Suche. Die endgültige Knotenmenge entsteht erst nach Freigabe der
Wegmenge. Die Reihenfolge für Auswahl und Archiv bleibt erhalten.

Vier Regionaldurchläufe mit den vorgefilterten Eingaben für Bayern und
Österreich liefen in der Reihenfolge alt, neu, neu, alt. Die ersten
2.000 Ziele wurden einzeln protokolliert. Die Werte betreffen den
Regionalprozess für Index und Archiv, ohne den separaten Importprozess.

| Messwert | Alt 1 | Neu 1 | Neu 2 | Alt 2 |
| --- | ---: | ---: | ---: | ---: |
| RSS zu Archivbeginn in MiB | 548,2 | 549,5 | 548,7 | 547,7 |
| RSS nach 2.000 Zielen in MiB | 664,1 | 638,1 | 637,4 | 665,8 |
| RSS-Spitze in MiB | 667,2 | 642,9 | 643,1 | 671,7 |
| Summierte RSS-Änderung während der ersten 2.000 Auswahlen in MiB | 106,3 | 78,8 | 78,9 | 108,6 |
| Dauer der ersten 2.000 Auswahlen in s | 4,65 | 4,64 | 4,64 | 4,67 |
| Archivierung insgesamt in s | 114,67 | 95,04 | 94,92 | 95,11 |

Nach den ersten 2.000 Zielen des ersten Referenzlaufs liefen parallel
Kompilierung und Tests. Für den Laufzeitvergleich dient das zweite Paar
ohne parallele Arbeiten. Die Spitze sank dort um 28,6 MiB. Beim Inn
sank der RSS-Anstieg während der Auswahl von 43,4 auf 23,6 MiB.
Bei der Donau blieb der Anstieg mit 34,7 statt 36,7 MiB hoch.
Der belegte Heap nach 2.000 Zielen lag in allen Läufen bei 349,7 MiB.

In beiden Paaren waren die 2.184.701.296 Bytes vor dem Archivverzeichnis
bytegleich. Alle drei Offsets und die Verzeichniseinträge für 39.436
Ziele stimmten bis auf Laufzeiten und die vom Worker abhängigen
Cache-Signaturen überein. Zwischen den beiden neuen Läufen waren
auch die Signaturen identisch. Der gesamte Prozessbaum des Vollbuilds
wurde in diesem Versuch nicht gemessen.

### Begrenzte Lesepuffer für Knoten-Weg-Index und Weglisten

Nach dem Sortieren liest der Regionalprozess die drei Dateiformate des
Knoten-Weg-Index über höchstens 1.024 Seiten mit je bis zu 8 KiB Nutzdaten.
Jede Seite hat einen festen Platz. Eine neue Seite ersetzt den bisherigen
Inhalt dieses Platzes. Die Suche kopiert einzelne Zeilen, sodass weitere
Abfragen während einer laufenden Iteration möglich bleiben. Beim Sortieren
und Verdichten wird die Datei weiterhin vollständig eingeblendet. Die
Größenangabe im Indexprotokoll umfasst die Datei und das Pufferbudget
und ist daher kein Messwert für den residenten Speicher.

Unter Unix lesen Indexaufbau, Auswahl, Hauptlaufreparatur und Serialisierung
die Knotenlisten ausgelagerter Wege in Abschnitten von bis zu 512 IDs
(4 KiB je aktivem Iterator). Kurze, bereits im Heap gespeicherte Listen
benötigen keinen zusätzlichen Lesepuffer. Bei Lesefehlern können beide
Datenstrukturen auf ihre unveränderliche Speicherabbildung zurückgreifen.
Außerhalb von Unix nutzen die Weglisten diese Abbildung grundsätzlich.

Der Vergleich mit „Neu 2“ aus dem vorigen Versuch verwendet dieselben
vorgefilterten Eingaben und dieselbe Detailmessung für 2.000 Ziele.
Im Vorlauf liefen parallel Kompilierung und Tests. Der abschließende
Lauf enthält zusätzlich die Korrektur für direkte Sprünge im Iterator.

| Messwert | Referenz | Vorlauf | Abschließender Lauf |
| --- | ---: | ---: | ---: |
| RSS nach Indexaufbau in MiB | 547,9 | 401,0 | 412,7 |
| RSS nach 2.000 Zielen in MiB | 637,4 | 477,0 | 502,1 |
| RSS-Spitze bis zum fertigen Archiv in MiB | 643,1 | 500,6 | 510,1 |
| RSS-Spitze einschließlich Export in MiB | 643,1 | 500,6 | 592,2 |
| RSS-Spitze des separaten Imports in MiB | 558,3 | 604,1 | 604,8 |
| Dauer der Archivierung ohne Export in s | 94,92 | 132,11 | 120,46 |

Bis zum Export sank die Spitze im abschließenden Lauf um 133,0 MiB.
Die Archivierung dauerte 25,54 s länger. Beim Export stieg die Spitze
nochmals um 82,1 MiB. Der gemeinsame Datenblock umfasst 205.522.601
Bytes und wird in einem Stück aus seiner Speicherabbildung geschrieben.
Der separate Import erreichte seine Spitze beim Aufbau der Gewässergruppen.
Schon direkt nach dem PBF-Import lag sein RSS bei 561,7 gegenüber
500,0 MiB in der Referenz. Die Ursache dieser Schwankung ist offen.
Der gesamte Prozessbaum wurde nicht gemessen.

In beiden Läufen stimmten die 2.184.701.296 Bytes vor dem Verzeichnis
und alle drei Offsets mit der Referenz überein. Das dekodierte Verzeichnis
für 39.436 Ziele unterschied sich nur in Laufzeiten und Cache-Signaturen.

### Gemeinsame Datensätze beim Regionalexport in Blöcken kopieren

Das frisch erzeugte Archiv behält die private Datei mit den gemeinsamen
Weg- und Relationsdatensätzen bis zum Export. Vor dem Kopieren gibt der
Export die Speicherabbildung frei, setzt die Datei auf den Anfang zurück
und liest sie mit einem 256-KiB-Puffer. Er prüft die kopierte Länge vor
dem Schreiben der Koordinaten und des Verzeichnisses. Anschließend wird
der Dateizugriff nicht mehr benötigt und der Dateideskriptor ist frei.

Der Vergleich verwendet den abschließenden Lauf des vorigen Versuchs
und dieselben Regionaldaten mit Detailmessung für 2.000 Ziele.

| Messwert | Vorher | Mit Lesepuffer |
| --- | ---: | ---: |
| RSS unmittelbar vor Export in MiB | 395,6 | 346,6 |
| Bisherige RSS-Spitze vor Export in MiB | 510,1 | 504,5 |
| RSS-Spitze einschließlich Export in MiB | 592,2 | 504,5 |
| Anstieg der Spitze beim Export in MiB | 82,1 | 0,0 |
| Archivierung ohne Export in s | 120,46 | 121,92 |
| RSS-Spitze des separaten Imports in MiB | 604,8 | 603,5 |

Der Export erhöhte die bisherige Spitze im neuen Lauf nicht mehr.
Der RSS unmittelbar vor dem Export lag allerdings bereits 49,0 MiB
niedriger. Die Differenz von 87,7 MiB zwischen den Prozessspitzen lässt
sich daher nicht vollständig dem Lesepuffer zuschreiben. Die Exportdauer
und der Speicherbedarf des gesamten Prozessbaums wurden nicht separat
gemessen.

Alle 2.184.701.296 Bytes vor dem Verzeichnis waren bytegleich. Die drei
Offsets und die dekodierten Einträge für 39.436 Ziele stimmten bis auf
Laufzeiten und Cache-Signaturen überein.

### Knotenreferenzen beim PBF-Import früher freigeben

Die native Vorauswahl zählt beim ersten Lesen alle Gruppen mit normalen
oder dicht kodierten Knoten. Unmittelbar nach der letzten solchen Gruppe
im zweiten Durchlauf gibt sie den Vektor mit den referenzierten IDs frei.
Das funktioniert auch bei Weggruppen zwischen zwei Knotengruppen. Für
die beiden vorgefilterten Eingaben entfallen damit während des folgenden
Wegimports jeweils 33,4 und 49,0 MiB an ID-Daten.

Die regionale Wegtabelle reserviert ihren Platz beim ersten ausgewählten
Weg einer Eingabe. Wenn die freie Kapazität knapp ist, zählt der Import
nur IDs, die in der bisherigen Tabelle fehlen. Nicht auflösbare Verweise
aus Relationen werden bereits nach der Suche in den Wegblöcken entfernt.
Das Protokoll zählt deshalb weniger Wege in der Vorauswahl. Der importierte
Bestand bleibt bei 956.107 Wegen. Für die Darstellbarkeitsprüfung von
Relationen werden benachbarte Knoten über den begrenzten Wegpuffer gelesen.

Isolierter Import von Bayern und Österreich mit denselben vorgefilterten
PBF-Dateien. Die Reihenfolge war alt, neu, alt, neu, neu, alt. Beim ersten
alten Lauf lief der Release-Build parallel. Seine Spitze lag bei 545,8 MiB.
Die Tabelle zeigt die übrigen Läufe ohne parallele Kompilierung.

| Messwert | Alt 2 | Alt 3 | Neu 1 | Neu 2 | Neu 3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| RSS nach PBF-Import in MiB | 563,5 | 561,4 | 490,0 | 490,0 | 487,1 |
| RSS nach Relationsgruppierung in MiB | 576,0 | 573,8 | 491,4 | 491,5 | 488,3 |
| RSS nach Komponentenbildung in MiB | 605,3 | 604,7 | 520,4 | 518,7 | 517,5 |
| RSS-Spitze bis zur Übergabe in MiB | 605,5 | 604,8 | 520,6 | 518,9 | 517,7 |
| Zeit bis zur Freigabe der Gruppen in s | 8,44 | 8,34 | 8,30 | 8,34 | 8,39 |

Koordinaten und serialisierte Gruppen für 39.436 Ziele waren in allen
sechs Läufen bytegleich. Die Messung erfasst die Änderungen gemeinsam.
Der Anteil der einzelnen Änderungen an der Einsparung ist offen.

Im anschließenden Archivlauf erreichte der separate Import 521,1 MiB,
der Regionalprozess einschließlich Export 500,0 MiB. Während eines Teils
des Laufs liefen Python-Tests parallel. Gegenüber dem vorigen Export
waren die 2.184.701.296 Bytes vor dem Verzeichnis bytegleich. Die drei
Offsets und das dekodierte Verzeichnis stimmten bis auf Laufzeiten und
Cache-Signaturen überein. Der gesamte Prozessbaum wurde nicht gemessen.

### Knotenexistenz direkt in der sortierten Koordinatendatei prüfen

Der isolierte Import ohne räumliche Einschränkung behält für jeweils
256 Koordinaten nur die erste ID im Arbeitsspeicher. Eine binäre Suche
in diesem Verzeichnis bestimmt den benötigten Block. Bis zu 128 Blöcke
mit je 6 KiB Nutzdaten bleiben für weitere Abfragen im Puffer. Ein
neuer Block ersetzt den bisherigen Inhalt seines Platzes. Unter Unix
ändert das positionsbezogene Lesen die Dateiposition für die spätere
Übergabe nicht. Bei Lesefehlern verwendet die Suche den betreffenden
Abschnitt der unveränderlichen Speicherabbildung. Nach der strukturellen
Prüfung werden Verzeichnis und Puffer zusammen freigegeben.

Bei 10.676.182 Knoten sank die Größe der Indexdaten einschließlich
Lesepuffer von 23.671.548 auf 1.122.112 Bytes. Das Verzeichnis wächst
mit der Knotenzahl, der Puffer bleibt auf 128 Plätze begrenzt.

Sechs isolierte Importe mit denselben vorgefilterten Eingaben für Bayern
und Österreich liefen in der Reihenfolge alt, neu, neu, alt, alt, neu.

| Messwert | Alt 1 | Alt 2 | Alt 3 | Neu 1 | Neu 2 | Neu 3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RSS nach PBF-Import in MiB | 486,6 | 438,3 | 490,0 | 468,9 | 468,8 | 469,0 |
| RSS nach Komponentenbildung in MiB | 518,0 | 466,2 | 520,7 | 500,0 | 500,0 | 499,9 |
| RSS-Spitze bis zur Übergabe in MiB | 518,2 | 506,2 | 520,9 | 500,1 | 500,1 | 500,1 |
| Strukturelle Prüfung ab bereitstehenden Eingaben in s | 0,304 | 0,308 | 0,310 | 0,369 | 0,375 | 0,378 |
| Zeit bis zur Aufteilung der Quelldaten in s | 9,76 | 9,57 | 9,47 | 9,51 | 9,59 | 9,50 |

Die mediane Prozessspitze sank um 18,1 MiB. In den neuen Läufen lag
sie jeweils knapp über 500 MiB am Ende der Komponentenbildung. Die
strukturelle Prüfung dauerte im Median 67 ms länger. Die Zeit bis zur
Aufteilung der Quelldaten blieb innerhalb der bisherigen Streuung.
Koordinaten und serialisierte Gruppen für 39.436 Ziele waren in allen
sechs Läufen bytegleich.

Im zusätzlichen Archivlauf liefen zeitweise Python-Tests parallel.
Der Import erreichte 468,9 MiB und der Regionalprozess einschließlich
Export 501,0 MiB. Die 2.184.701.296 Bytes vor dem Archivverzeichnis
und die drei Offsets waren gegenüber dem vorigen Archiv unverändert.
Das dekodierte Verzeichnis stimmte bis auf Laufzeiten und Cache-Signaturen
überein. Die Speicherwerte betreffen Einzelprozesse. Der gesamte
Prozessbaum wurde in diesem Versuch nicht gemessen.

### Flusskennungen zwischen Wegen teilen

Die Gruppierung legt für jede zusammenhängende Gruppe gleichnamiger
Wege eine gemeinsame Flusskennung an. Die Einträge stehen in einem
nach numerischer Weg-ID sortierten Vektor. Die Suche verwendet eine
binäre Suche. Beim Einlesen der regionalen Übergabedatei und des Archivs
werden gleiche Kennungen wieder zusammengeführt. Die temporäre Menge
zur Erkennung gleicher Zeichenketten entfällt nach dem Einlesen.
Serialisierung und Cache-Berechnung behalten die numerische Reihenfolge.

Sechs isolierte Importe der vorgefilterten Daten für Bayern und Österreich
liefen in der Reihenfolge alt, neu, neu, alt, alt, neu.

| Messwert | Alt 1 | Alt 2 | Alt 3 | Neu 1 | Neu 2 | Neu 3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Belegter Heap vor Aufbau der Zuordnung in MiB | 314,38 | 314,38 | 314,38 | 314,38 | 314,38 | 314,38 |
| Belegter Heap danach in MiB | 335,34 | 335,34 | 335,34 | 329,21 | 329,21 | 329,21 |
| Belegter Heap nach Freigabe der Gruppen in MiB | 322,42 | 322,42 | 322,42 | 316,29 | 316,29 | 316,29 |
| Aufbau der Gruppen und Zuordnungen in ms | 35,0 | 36,5 | 35,3 | 14,6 | 14,9 | 15,9 |
| RSS-Spitze bis zur Übergabe in MiB | 501,8 | 484,4 | 485,3 | 488,1 | 487,9 | 488,3 |

Der belegte Heap sank in allen Läufen um 6,13 MiB. Die mediane
RSS-Spitze lag mit 488,1 gegenüber 485,3 MiB um 2,8 MiB höher.
Die Schwankung der Referenzläufe lässt keine verlässliche Aussage
zur Veränderung der Prozessspitze zu. Alle neuen isolierten Importe
blieben unter 500 MiB.

Die 186.448 Wegzuordnungen zu 35.887 Flusskennungen waren in den
sechs Übergabedateien bytegleich (4.677.131 Bytes). Auch Koordinaten
und serialisierte Gruppen für 39.436 Ziele stimmten bytegleich überein.

Im Archivlauf mit zeitweise parallelen Python-Tests erreichte der
Import 481,7 MiB, der Regionalprozess einschließlich Export 483,5 MiB.
Die 2.184.701.296 Bytes vor dem Archivverzeichnis und die drei Offsets
waren unverändert. Das dekodierte Verzeichnis stimmte bis auf Laufzeiten
und Cache-Signaturen überein. Der gesamte Prozessbaum wurde nicht gemessen.

### Vollbuild nach den Änderungen an Import, Index und Archiv (flatlinks4)

Auf megatherium liefen Bayern und Österreich mit vier Workern,
Vierergruppen, Statistik und denselben Eingaben wie bei transfer4.
Die 7.148 Stichproben summieren den RSS der Build-Prozesse im Abstand
von etwa 230 ms. Gemeinsam genutzte Seiten können mehrfach eingehen,
kurze Spitzen zwischen den Stichproben fehlen gegebenenfalls. Der
Vergleich umfasst alle Änderungen seit transfer4.

| Messwert | transfer4 | flatlinks4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 473,3 MiB | 503,4 MiB |
| Regionalimport, Einzelprozess | 610,7 MiB | 494,1 MiB |
| Regionalimport, Prozessbaum | 648,9 MiB | 530,8 MiB |
| Regionalphase einschließlich Index und Archiv, Prozessbaum | 706,2 MiB | 532,0 MiB |
| Flussgruppen, Prozessbaum | 565,3 MiB | 553,1 MiB |
| Während des Katalogprozesses, Prozessbaum | 651,9 MiB | 632,4 MiB |
| Gesamtspitze, Prozessbaum | 706,2 MiB | 644,5 MiB |
| Laufzeit ab Shell-Aufruf | 1.627,8 s | 1.645,5 s |

Die Gesamtspitze sank um 8,7 Prozent. Zum Ziel von 500 MiB fehlen
144,5 MiB. Die höchste Stichprobe fiel in die Abschlussphase nach
dem Ende des Katalogprozesses. Nach 1.562,73 s belegte der Prozess
für die Finalisierung allein 634,0 MiB. Sein RSS lag nach den
Katalogkacheln bei 453,1 MiB, nach der Website-Erzeugung bei
555,7 MiB und am Ende von `site_install` bei 633,5 MiB.
In dieser Phase materialisiert `snapshot_files` die Dateiliste als
JSON-Array. Als Nächstes lohnt sich eine getrennte Messung vor und
nach Erfassung der Dateien, Prüfsummenberechnung und Schreiben des
Zustands. Auch bei einer Senkung dieser Spitze bleiben Katalogaufbau,
Flussgruppen und Regionalphase oberhalb des Ziels.

Bei der Donau erreichte Gruppe 259 mit 553,1 MiB die höchste Stichprobe
der Flussverarbeitung. 372,9 MiB entfielen auf den Flussprozess und
165,4 MiB auf den übergeordneten Modellprozess.

Alle 337.660 Dateien stimmten in Größe und SHA-256 mit dem Bericht
überein. Gegenüber transfer4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Die strukturelle QA und alle 39.436 Statuswerte
stimmten überein. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111
fehlen weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem
Bericht überein. Alle Zähler in `retained_after` waren null.

### Website-Dateiliste während der Installation schrittweise schreiben

Bei einer neuen Veröffentlichung schreibt der Abschlussprozess die
Dateieinträge in der bisherigen sortierten Reihenfolge einzeln in eine
temporäre Datei. Für die Ergebnisprüfsumme, den Website-Zustand und
die Übergabe an den übergeordneten Prozess liest er jeweils einen
Eintrag nach dem anderen mit 256 KiB Puffer. Nach der Übergabe wird die
temporäre Datei freigegeben. Die Verzeichniseinträge zum Sortieren
bleiben je geöffnetem Verzeichnis im Speicher. Die Prüfung bestehender
Caches vergleicht jeden Eintrag direkt mit dem gespeicherten Zustand.
Sie braucht keine zweite vollständige Liste für den Ist-Zustand.

Der isolierte Abschlussprozess gibt die Flussdaten aus dem Zwischenbericht
nach der Signaturprüfung und vor dem Laden des Manifests frei. Beim
Diagnoselauf bleiben sie für dessen eigenen Bericht erhalten.
Der übergeordnete Prozess liest die Übergabedatei nach dem Ende des
Abschlussprozesses weiterhin vollständig ein. Auch beim direkten Build
ohne separaten Abschlussprozess und beim Diagnoselauf wird die Dateiliste
für das endgültige JSON-Ergebnis vollständig aufgebaut.

Isolierter Vergleich in zwei separaten Release-Testprozessen auf
megatherium mit den 193.242 Website-Dateien von flatlinks4. Zuerst lief
die Variante mit allen JSON-Einträgen im Speicher, anschließend die mit
temporärer Datei. Beide verwendeten dieselbe Verzeichnisreihenfolge,
Dateiprüfung und dieselben Testmetadaten. Nach der Erfassung berechnete
jeder Prozess den SHA-256-Wert des Ergebnisses und serialisierte es
zweimal in eine Ausgabe ohne Datenspeicherung.

| Messwert | JSON-Liste im Speicher | Temporäre Datei |
| --- | ---: | ---: |
| RSS zu Beginn | 2,5 MiB | 2,5 MiB |
| RSS nach Erfassung | 169,4 MiB | 13,1 MiB |
| RSS-Spitze | 169,6 MiB | 13,3 MiB |
| Erfassung | 33,08 s | 32,99 s |
| Gesamtzeit | 33,20 s | 33,13 s |

Die Ergebnisprüfsummen waren identisch. Die isolierte RSS-Spitze sank
um 156,3 MiB. Das einzelne Laufpaar erlaubt keine Aussage zu einem
Geschwindigkeitsvorteil. Der Versuch enthält weder die vorausgehende
Website-Erzeugung noch die tatsächlichen Schreibvorgänge für Zustand
und Übergabedatei. Die Differenz lässt sich daher nicht von der
Gesamtspitze des Vollbuilds abziehen.

### Vollbuild mit schrittweiser Website-Dateiliste (sitespool4)

Auf megatherium liefen Bayern und Österreich mit denselben Eingaben,
vier Workern, Vierergruppen und Statistik wie bei flatlinks4. Die 7.104
Stichproben summieren den RSS der Prozesse im Abstand von etwa 231 ms.
Gemeinsam genutzte Seiten können mehrfach eingehen. Kurze Spitzen
zwischen zwei Stichproben können fehlen.

| Messwert | flatlinks4 | sitespool4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 503,4 MiB | 422,0 MiB |
| Regionalimport, Prozessbaum | 530,8 MiB | 523,1 MiB |
| Regionalphase einschließlich Index und Archiv, Prozessbaum | 532,0 MiB | 526,4 MiB |
| Flussgruppen, Prozessbaum | 553,1 MiB | 563,8 MiB |
| Während des Katalogprozesses, Prozessbaum | 632,4 MiB | 635,3 MiB |
| Nach Katalogende bis zum Ende der Finalisierung, Prozessbaum | 644,5 MiB | 473,4 MiB |
| Gesamtspitze, Prozessbaum | 644,5 MiB | 635,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.645,5 s | 1.641,0 s |

Nach Ende des Katalogprozesses sank die Spitze des Prozessbaums um
171,1 MiB. Dazu tragen sowohl die frühere Freigabe der Flussdaten
als auch die schrittweise Verarbeitung der Dateiliste bei. Das Laufpaar
trennt die Effekte nicht. Unterschiede in den früheren Build-Phasen
lassen sich diesen Änderungen nicht zuordnen.

| Abschlussprozess | flatlinks4 | sitespool4 |
| --- | ---: | ---: |
| RSS nach Katalogkacheln | 453,1 MiB | 359,7 MiB |
| RSS zu Beginn der Website-Installation | 555,7 MiB | 457,5 MiB |
| RSS am Ende der Website-Installation | 633,5 MiB | 426,9 MiB |
| Bisherige RSS-Spitze am Ende der Installation | 633,5 MiB | 458,4 MiB |
| Dauer der Website-Installation | 33,39 s | 33,75 s |

Die höchste Stichprobe des neuen Vollbuilds lag während des
Katalogprozesses. Nach 1.450,05 s entfielen 478,3 MiB auf den
Katalogprozess und 139,8 MiB auf den wartenden Abschlussprozess.
Die Gesamtspitze sank um 9,25 MiB. Zum Ziel fehlen 135,3 MiB.
Der Abschlussprozess hält die geprüften Flussdaten während der
Katalogerstellung noch für die spätere Signaturprüfung bereit.
Als nächsten Schritt bietet es sich an, die Daten nach dem Schreiben
von `rows.json` freizugeben und für die Prüfung nur die benötigten
Felder aus einer integritätsgeprüften Übergabedatei zu lesen.
Auch die Regionalphase und Gruppe 259 mit der Donau liegen über 500 MiB.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber flatlinks4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturelle QA und alle 39.436 Statuswerte
sind gleich. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
Die CLI-Statistik stimmt mit dem Bericht überein. Alle Zähler in
`retained_after` sind null.

### Flussdaten vor dem Katalogprozess freigeben (rowrelease4)

Ein isolierter Versuch mit dem Zwischenberichtsformat und den 39.436
Flusszeilen aus sitespool4 zeigte, warum eine frühere Freigabe allein
nicht genügte. Nach dem Verwerfen der JSON-Objekte sank der belegte Heap
von rund 122 MiB auf unter 0,1 MiB, der RSS aber nur von 139,2 auf
136,7 MiB. Auch die optionale Speicherfreigabe des macOS-Allocators
änderte daran in diesem Versuch nichts.

Der Abschlussprozess hält die Dateilisten im Zwischenbericht deshalb
zunächst als JSON-Text. Für die Prüfung der drei Ausgabedateien wird
jeweils nur eine Liste dekodiert. Die normalisierten Listen erfolgreicher
Flüsse werden nach ID sortiert als `rows.json` geschrieben und vor dem
Start des Katalogprozesses freigegeben. Der Abschlussprozess berechnet
SHA-256 beim Schreiben. Der Katalogprozess prüft den Wert beim Lesen.
Nur bei ausstehender Website-Erstellung liest der Elternprozess die
Tabelle nach Rückkehr des Kindes zur Signaturprüfung erneut ein. Auch
dabei prüft er die Dateiintegrität. Die Dateilisten bleiben bei diesem
Schritt als JSON-Text erhalten. Der Diagnoselauf behält seine eigenen
Flusszeilen für den Bericht.

Vollbuild auf megatherium mit Bayern und Österreich, vier Workern,
Vierergruppen und Statistik wie bei sitespool4. Die 7.077 Stichproben
summieren den RSS der Prozesse im Abstand von etwa 233 ms. Gemeinsame
Seiten können mehrfach eingehen, kurze Spitzen zwischen Stichproben
können fehlen.

| Messwert | sitespool4 | rowrelease4 |
| --- | ---: | ---: |
| Gebietsgrenzen, Prozessbaum | 422,0 MiB | 527,2 MiB |
| Regionalimport, Prozessbaum | 523,1 MiB | 545,2 MiB |
| Regionalphase einschließlich Index und Archiv, Prozessbaum | 526,4 MiB | 555,9 MiB |
| Flussgruppen, Prozessbaum | 563,8 MiB | 605,3 MiB |
| Elternprozess bei der höchsten Stichprobe der Katalogphase | 139,8 MiB | 55,3 MiB |
| Katalogprozess bei derselben Stichprobe | 478,3 MiB | 476,4 MiB |
| Während des Katalogprozesses, Prozessbaum | 635,3 MiB | 544,8 MiB |
| Nach Katalogende bis zum Ende der Finalisierung, Prozessbaum | 473,4 MiB | 464,1 MiB |
| Gesamtspitze, Prozessbaum | 635,3 MiB | 605,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.641,0 s | 1.646,7 s |

Die Spitze der Katalogphase sank um 90,5 MiB. Vor dem erneuten Laden
des Website-Manifests lag der RSS des Abschlussprozesses bei 85,5 MiB.
Die Unterschiede in den früheren Phasen können nicht durch die Änderung
am später gestarteten Abschlussprozess erklärt werden.

Die höchste Stichprobe des neuen Builds lag bei 298,60 s in Gruppe 259
mit der Donau. Auf den Flussprozess entfielen 387,7 MiB, auf den
Modellprozess 171,4 MiB und auf die übrigen Prozesse 46,2 MiB.
Im vorigen Lauf waren es in derselben Gruppe 385,5, 157,8 und 20,5 MiB.
Zum Gesamtziel fehlen 105,3 MiB. Der nächste Ansatz ist die Freigabe
der vom Modellprozess gehaltenen Daten vor dem Start großer Flussgruppen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber sitespool4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturelle QA und alle Statuswerte sind
identisch. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein und alle Zähler in `retained_after` sind null.

### Gebietsverzeichnis erst nach der letzten Flussgruppe erstellen (arearows)

Der räumliche Index hält die Metadaten als typisierte Datensätze.
Bei Flussabfragen entstehen JSON-Objekte nur für Treffer. Der Modellprozess
fordert das vollständige Verzeichnis der 11.904 Gebiete erst beim Freigeben
des Index an und verschiebt es in den Bericht. Das Worker-Protokoll liefert
das Verzeichnis wie bisher direkt beim Anlegen des Index.

Je ein Lauf vor und nach der Änderung umfasste zwölf Flüsse aus den Gruppen
1, 258 und 259 von rowrelease4 mit vier Workern und vier Flüssen pro Gruppe.
Nach der Freigabe der Archivseiten für die Donau sank der belegte Heap des
Modellprozesses von 47,4 auf 30,7 MiB, sein RSS von 94,9 auf 59,8 MiB.
Bei der höchsten gemeinsamen RSS-Stichprobe von Modell- und Flussprozess
in dieser Gruppe sank die Summe von 477,2 auf 463,9 MiB. Der Flussprozess
allein belegte dabei 382,3 bzw. 404,1 MiB. Die Messung erfasst weder die
vorherigen 258 Gruppen vollständig noch den gesamten Prozessbaum. Das
500-MiB-Ziel muss deshalb weiterhin im Vollbuild geprüft werden.

Alle 36 veröffentlichten Dateien stimmen in SHA-256 überein. In den zwölf
internen Zustandsdateien unterscheiden sich nur Laufzeiten, Signaturen und
Zeilenprüfsummen. Gebietsverzeichnis, Flussfakten, strukturelle QA und
Ergebniszähler sind unverändert. Alle Zähler in `retained_after` sind null.

### Kanten für unterirdische Abschnitte aus dem Graphen lesen (tunnel1)

Die native Astberechnung sortiert Verweise auf die vorhandenen Kanten
nach ihren ungerichteten Knotenpaaren. Die Reihenfolge im Graphen bleibt
erhalten. Kanten und Weglisten werden nicht mehr kopiert. Die Abfrage
des Hauptlaufs folgt direkt auf die Nebenläufe. Vor der Berechnung der
direkten Äste wird der Index freigegeben.

Im selben Ausschnitt wie bei arearows (je ein Lauf, zwölf Flüsse) sank
der belegte Heap der Donau vor den direkten Ästen von 183,8 auf 144,3 MiB.
Das vom Betriebssystem gemeldete RSS-Maximum des Flussprozesses sank
von 410,7 auf 357,0 MiB. Bei der höchsten gemeinsamen Stichprobe sank
sein RSS von 404,1 auf 350,8 MiB und die Summe mit dem Modellprozess von
463,9 auf 410,6 MiB. Der Zeitpunkt der RSS-Freigabe schwankt. Die Differenz
der Spitzen lässt sich daher nicht vollständig dem Index zuschreiben.
Das Ziel für den gesamten Prozessbaum bleibt im Vollbuild zu überprüfen.

Die 36 veröffentlichten Dateien sind bytegleich. Die zwölf Zustandsdateien
stimmen nach Ausklammern von Laufzeiten, Signaturen und Zeilenprüfsummen
überein. Flussfakten, Gebietsverzeichnis und strukturelle QA sind ebenfalls
gleich. Alle Zähler in `retained_after` sind null.

### Vollbuild mit kompakten Gebiets- und Kantendaten (tunnel4)

Bayern und Österreich, vier Worker, vier Flüsse pro Gruppe und dieselben
Einstellungen wie bei rowrelease4. Die Messung summiert die RSS-Werte
des Prozessbaums je Stichprobe mit 200 ms Pause zwischen den Abfragen.
Kurze Spitzen können zwischen die Stichproben fallen.

| Messwert | rowrelease4 | tunnel4 |
| --- | ---: | ---: |
| Gebietsgrenzen | 527,2 MiB | 458,5 MiB |
| Regionalimport | 545,2 MiB | 534,9 MiB |
| Regionalphase einschließlich Index und Archiv | 555,9 MiB | 534,9 MiB |
| Flussgruppen | 605,3 MiB | 488,8 MiB |
| Katalogphase | 544,8 MiB | 525,6 MiB |
| Nach Katalogende | 464,1 MiB | 459,5 MiB |
| Gesamtspitze | 605,3 MiB | 534,9 MiB |
| Laufzeit ab Shell-Aufruf | 1.646,7 s | 1.638,2 s |

Die höchste Stichprobe der Flussgruppen lag erneut bei Gruppe 259 mit der
Donau. Der Flussprozess belegte 344,0 MiB, der Modellprozess 131,7 MiB
und die übrigen Prozesse 13,0 MiB. Auch der RSS der übrigen Prozesse
schwankte zwischen den Läufen. Die Gesamtspitze lag nach 83,23 s beim
Regionalimport, davon 494,3 MiB im Importprozess. Zum Ziel fehlen
34,9 MiB. Auch der Katalog liegt um 25,6 MiB über dem Ziel.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber rowrelease4 änderten sich nur die Build-Zeitstempel
in Impressum und Statistik. Strukturelle QA und Statuswerte sind gleich.
39.434 von 39.436 Flüssen wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein und alle Zähler in `retained_after` sind null.

### Normalisierte Wegnamen nur bei Bedarf speichern (wayname)

Jeder Tabellenplatz hält auf megatherium für den normalisierten Namen
noch 8 statt 24 Bytes. Nur nichtleere Namen benötigen eine zusätzliche
Allokation. Im JSON bleibt der Name eine Zeichenkette. Die konservative
Budgetschätzung behält ihre Pauschale pro Tabellenplatz und berücksichtigt
die zusätzliche Allokation pro benanntem Weg. Dadurch steigt der Schätzwert
für diesen Datensatz um 6,6 MiB, obwohl der gemessene Heap sinkt.

Je zwei isolierte Läufe des Regionalimports mit denselben vorgefilterten
PBF-Dateien aus Bayern und Österreich, einschließlich Snapshot und Übergabe
an den Indexprozess. Die RSS-Maxima des Importprozesses lagen vorher bei
479,0 und 485,5 MiB und danach bei 461,8 und 458,0 MiB. Nach der Gruppierung
sank der belegte Heap in beiden Paaren von 329,2 auf 306,0 MiB. Die Messung
erfasst den Importprozess allein. Das Ziel von 500 MiB für den Prozessbaum
bleibt offen.

Beide Vergleiche ergaben identische Koordinaten, Gruppen, Wege, Relationen,
Tag-Reihenfolgen, strukturelle QA und Auswahl aller 39.436 Flussziele.
Zeitmessungen, Speicherbudgetschätzung und Cache-Signaturen wurden beim
Vergleich der Übergabedaten ausgeklammert. Der nächste Ansatz ist die
Speicherspitze beim Aufteilen und Schreiben der regionalen Quelldaten.

### Knotenlisten vor der Aufteilung gepuffert lesen (sourceids)

Der Katalog-Snapshot prüft zuerst die Tags möglicher Wasserflächen.
Er und die Strukturprüfung lesen die benötigten Knoten-IDs gepuffert,
damit die Seiten der dateibasierten Weglisten bis zur Aufteilung nicht
im RSS bleiben. Bei mehr als 32 Knoten werden für die Endpunkte nur
die beiden äußeren IDs gelesen. Die Liste der Dateipositionen reserviert
nach einer Zählung Platz für genau 675.742 Wege (10,3 statt 16,0 MiB).

Nach dem Kompilieren liefen Referenz und neue Version zweimal abwechselnd
mit denselben vorgefilterten Bayern- und Österreich-Daten. Gemessen wurde
der isolierte Importprozess einschließlich Snapshot und Übergabe.

| Messwert | Vorher | Nachher |
| --- | ---: | ---: |
| RSS bei fertiger Liste der Wegpositionen | 461,1 / 461,2 MiB | 368,5 / 371,9 MiB |
| Belegter Heap zu diesem Zeitpunkt | 314,1 MiB | 308,4 MiB |
| RSS-Maximum des Importprozesses | 461,4 / 461,5 MiB | 410,5 / 428,5 MiB |
| Zeit bis zum Ende der Aufteilung | 9,6 / 9,6 s | 9,8 / 9,7 s |

Die Spitze lag jetzt beim Einlesen bzw. Gruppieren. Die RSS-Werte schwanken
bereits vor der geänderten Phase. In zwei Vorläufen mit paralleler
Kompilierung bei der Referenz lagen die Maxima bei 438,4 und 425,3 MiB
gegenüber 429,3 und 430,7 MiB. Das Ziel für den gesamten Prozessbaum
bleibt im Vollbuild zu überprüfen.

Beide abwechselnden Vergleiche ergaben identische Koordinaten, Gruppen,
Quelldatensätze, Dateipositionen und dekodierte Snapshot-Daten. Auch die
Strukturprüfung, die Budgetschätzung und die Auswahl der 39.436 Flussziele
stimmen überein. Ausgenommen waren Laufzeiten und Cache-Signaturen.

### Flussanschlüsse je Gewässer einzeln verarbeiten (catports)

Der Katalogprozess liest die verbundenen Flüsse nacheinander. Nach der
Berechnung der Uferkontakte gibt er das jeweilige Modell und GeoJSON frei.
Für fehlende Kontakte bleiben nur die Verbindung, Hauptlaufgeometrien
und Ersatzgeometrie bis nach der Sortierung der Uferkontakte erhalten.
Die Übergabe an die Berechnung vermeidet eine weitere JSON-Kopie.

Beim Bodensee (16 Flüsse, größte Summe der angeschlossenen Modell- und
GeoJSON-Dateien) sank das RSS-Maximum der separaten Gewässerveröffentlichung
in zwei abwechselnden Vergleichen von 192,5 bzw. 190,7 auf 33,7 bzw.
33,9 MiB. Rückgaben und Dateien sind bytegleich.

Die isolierte Katalogstufe verwendete denselben regionalen Snapshot und
die 39.434 erfolgreichen Flüsse aus tunnel4. Für 8.705 Gewässer mit
10.767 Verbindungen dauerte die Veröffentlichung im Vergleich ohne
parallele Kompilierung 26,1 bzw. 18,0 s. Das Prozessmaximum lag bereits
beim Polygonaufbau und betrug 382,4 bzw. 379,2 MiB. Ein weiterer
Referenzlauf während der Kompilierung erreichte 370,0 MiB. Die Messung
zeigt deshalb keine belastbare Senkung des gesamten Katalogmaximums.
Das 500-MiB-Ziel für den Prozessbaum bleibt im Vollbuild zu überprüfen.

Die SHA-256-Werte beider Referenzläufe stimmen für alle 26.116
Gewässerdateien, das Manifest und den GeoJSON-Katalog mit der neuen
Version überein. Alle neuen Gewässerdateien wurden zusätzlich auf
Dateigröße und SHA-256 geprüft.

### Gewässerpolygone gruppenweise laden und Vollbuild prüfen (polyspool4)

Der native Katalogprozess schreibt jedes verbundene Polygon als WKB mit
Objektdaten und Flussverbindungen in eine anonyme temporäre Datei. Pro
Gruppe bleiben die Dateibereiche und die gemeinsamen Stammdaten erhalten.
Nach Freigabe des Flusskatalogs lädt die Flächenberechnung jeweils nur
die Teile eines Gewässers in Quellreihenfolge. Der zusätzliche Dateizugriff
benötigt temporären Plattenplatz. Der Einzelaufruf ohne nativen Katalog
arbeitet weiterhin im Speicher.

Vollbuild mit Bayern und Österreich, vier Workern und vier Flüssen pro
Gruppe. Die Werte sind die höchsten beobachteten RSS-Summen des
Prozessbaums mit 200 ms Pause zwischen den Stichproben.

| Phase | tunnel4 | polyspool4 |
| --- | ---: | ---: |
| Gebietsgrenzen | 458,5 MiB | 461,9 MiB |
| Regionalimport | 534,9 MiB | 477,4 MiB |
| Regionalphase einschließlich Index und Archiv | 534,9 MiB | 501,1 MiB |
| Flussgruppen | 488,8 MiB | 518,6 MiB |
| Katalogphase | 525,6 MiB | 469,4 MiB |
| Nach Katalogende | 459,5 MiB | 471,9 MiB |
| Gesamtspitze | 534,9 MiB | 518,6 MiB |
| Laufzeit ab Shell-Aufruf | 1.638,2 s | 1.646,9 s |

Der Vergleich umfasst auch die Änderungen an Wegnamen, Knotenlisten und
Flussanschlüssen. Der Katalogprozess allein meldete 397,3 MiB maximalen
RSS gegenüber 497,0 MiB im vorigen Lauf. Die Gesamtspitze in
diesem Lauf lag nach 303,75 s in Gruppe 259 mit der Donau. Dort belegten
Flussprozess und Modellprozess 355,6 und 148,2 MiB. Das Ziel von 500 MiB
wurde um 18,6 MiB überschritten. Auch die Regionalphase liegt mit 501,1 MiB
knapp darüber. Die Flussgruppen schwanken zwischen Läufen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht überein.
Gegenüber tunnel4 änderten sich nur Zeitstempel in Impressum und Statistik.
Die strukturelle QA und alle Statuswerte sind gleich. 39.434 Flüsse wurden
erzeugt, bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null.

### Knotentags aus dem Regionalarchiv bedarfsgerecht lesen (danube259)

Der Regionalprozess schreibt die Tags der 68.221 markierten Knoten zu
den gemeinsamen Weg- und Relationsdaten. Der Modellprozess hält dazu ein
sortiertes Verzeichnis aus Knoten-ID und Dateibereich. Für die isolierte
Flussgruppe werden nur die ausgewählten Tags direkt aus dem Archiv in die
Eingabedatei geschrieben. Die lokale Verarbeitung und die Prüfung von
Review-Entscheidungen dekodieren sie je Auswahl. Beim Ersetzen der
Archivabbildung werden auch die zuvor berührten Tag-Seiten freigegeben.

Der Test verarbeitet die ersten 259 Gruppen von polyspool4 mit vier
Workern, vier Zielen je Gruppe und aktivierten Gebieten. Die Messwerte
stammen aus drei aufeinanderfolgenden Läufen nach Ende der Kompilierung.
Ein früherer Referenzlauf mit gleichzeitig aktiven Compilern ist wegen
starker RSS-Schwankungen aus der Tabelle ausgenommen.

| Messwert bei Gruppe 259 (MiB) | Neu 1 | Referenz | Neu 2 |
| --- | ---: | ---: | ---: |
| Modellprozess, belegter Heap nach Freigabe der Archivseiten | 13,1 | 32,5 | 13,1 |
| Modellprozess, RSS zum selben Zeitpunkt | 91,2 | 113,0 | 89,8 |
| Höchste gemeinsame RSS-Stichprobe von Modell- und Flussprozess | 438,9 | 485,5 | 411,7 |

Der belegte Heap sank reproduzierbar um 19,4 MiB. Der RSS beider Prozesse
schwankte während der Donau-Berechnung. Der Test umfasst nur 1.036 Ziele
und einen kleineren Archivindex als der Vollbuild. Das 500-MiB-Ziel für
den gesamten Prozessbaum lässt sich daraus noch nicht bestätigen.

Alle 3.105 veröffentlichten Dateien der 1.035 erfolgreichen Flüsse sind
bytegleich. Für Q1644 fehlen weiterhin Hauptflusskanten. Gebietsverzeichnis,
Strukturprüfung, Statuswerte und Flussfakten stimmen überein. Alle Zähler
in `retained_after` sind null.

### Knotentags im isolierten Regionalindex (regtags4)

Der Indexprozess liest die Tags der 68.221 markierten Knoten als je einen
JSON-Wert ein. Beim Berechnen der Flusssignaturen verwendet er die
unveränderten JSON-Bytes. Nach der letzten Auswahl schreibt er diese Bytes
in das gemeinsame Archiv und gibt jeden Wert direkt nach dem Kopieren frei.
Der Modellprozess liest die Tags wie im Versuch danube259 je Auswahl.

Vollbuild mit Bayern und Österreich, vier Workern und vier Zielen je
Gruppe. Die Tabelle zeigt die höchste gemeinsame RSS-Stichprobe des
Prozessbaums je Phase. Die Laufzeit umfasst den Aufruf ab der Shell.

| Phase | polyspool4 | regtags4 |
| --- | ---: | ---: |
| Gebietsgrenzen | 461,9 MiB | 521,3 MiB |
| Regionalimport | 477,4 MiB | 482,5 MiB |
| Regionalphase einschließlich Index und Archiv | 501,1 MiB | 514,6 MiB |
| Flussgruppen | 518,6 MiB | 450,1 MiB |
| Katalogphase | 469,4 MiB | 466,3 MiB |
| Nach Katalogende | 471,9 MiB | 462,7 MiB |
| Gesamtspitze | 518,6 MiB | 521,3 MiB |
| Laufzeit | 1.646,9 s | 1.629,4 s |

Der Regionalprozess allein belegte vor dem Indexaufbau 371,9 statt
391,8 MiB. Sein maximaler RSS sank von 478,4 auf 461,8 MiB. Zur höchsten
Stichprobe der Regionalphase belegten die übrigen Prozesse zusammen
52,9 statt 22,7 MiB. Damit blieb auch diese Phase über 500 MiB.
Die Gesamtspitze lag bei der Vorbereitung der Gebietsgrenzen und
überschritt das Ziel um 21,3 MiB. Die Flussgruppen erreichten ihre
Spitze erneut bei der Donau in Gruppe 259. Die RSS-Werte schwanken
zwischen Läufen, insbesondere bei den Gebietsgrenzen und Flussgruppen.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber polyspool4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Statuswerte sind gleich.
39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Alle Zähler in `retained_after` sind null.

### Gemeinsame PBF-Auswahl vor dem Grenzimport beenden (areasplit)

Bei aktivierter gemeinsamer PBF-Auswahl schreibt ein eigener Prozess
die gefilterten Dateien ins bestehende temporäre Build-Verzeichnis.
Der Modellprozess wartet auf den erfolgreichen Abschluss und startet
erst dann den Grenzimport. Der Regionalimport verwendet dieselben Dateien.
Ohne gemeinsame Auswahl bleibt der bisherige Ablauf erhalten.

Vier abwechselnde Läufe mit Bayern und Österreich ohne gleichzeitige
Kompilierung. Gemessen wurde der RSS des jeweils aktiven Arbeitsprozesses
mit 100 ms Pause zwischen Stichproben. Die Laufzeit umfasst beide Schritte.

| Messwert | Alt 1 | Neu 1 | Alt 2 | Neu 2 |
| --- | ---: | ---: | ---: | ---: |
| PBF-Auswahl, Maximum in MiB | 304,1 | 273,2 | 305,3 | 303,1 |
| Grenzimport, erste Stichprobe in MiB | 300,8 | 2,2 | 302,1 | 2,0 |
| Grenzimport und Polygonaufbau, Maximum in MiB | 466,1 | 195,2 | 467,7 | 196,9 |
| Maximum beider Schritte in MiB | 466,1 | 273,2 | 467,7 | 303,1 |
| Laufzeit in Sekunden | 66,0 | 66,5 | 65,6 | 66,1 |

Im alten Ablauf blieb ein großer Teil des RSS nach der Auswahl bis zum
Grenzimport erhalten. Die Prozessgrenze verhindert diese Überlagerung.
Die Auswahl selbst schwankte in den neuen Läufen um rund 30 MiB. Die
genaue Ursache der 60 MiB Differenz zwischen früheren Vollbuilds ist
damit nicht abschließend geklärt. Die Messung erfasst weder die Eltern
noch die späteren Build-Phasen und belegt kein Gesamtmaximum unter 500 MiB.

Alle vier Läufe erzeugten 11.904 Polygone mit 83.256.268 bytegleichen
WKB-Bytes. Quellsignatur, Metadaten, Begrenzungsrahmen, Offsets und
Speicherschätzung stimmen überein. Der Integrationstest prüft zusätzlich
die Reihenfolge der beiden Prozesse und die Ausgabe aller Archivvarianten.

### Koordinaten im Regionalindex seitenweise lesen (coordpages4)

Der isolierte Regionalindex verwendet die sortierte Koordinatendatei
auch nach dem Import. Das Verzeichnis und 128 Cacheplätze mit je 256
Knoten benötigen für 10.676.182 Knoten zusammen 1.122.112 Bytes. Die
bisherige Delta-Tabelle belegte 87.316.186 Bytes. Beim Nachladen einer
Seite bleiben die ursprünglichen Koordinatenbits erhalten. Die Übergabe
ins Regionalarchiv kopiert die Datei sequenziell. Die Budgetprüfung
berücksichtigt weiterhin die gesamte abgebildete Datei und den Cache.

Vollbuild mit Bayern und Österreich, vier Workern und vier Zielen je
Gruppe. Die Werte zeigen die höchste RSS-Summe im Prozessbaum je Phase
bei 200 ms Pause zwischen den Stichproben. Der Regionalimport ist separat
ausgewiesen. Die neue Version enthält auch die getrennte PBF-Auswahl.

| Phase | regtags4 | coordpages4 |
| --- | ---: | ---: |
| PBF-Auswahl und Gebietsgrenzen | 521,3 MiB | 344,7 MiB |
| Regionalimport | 482,5 MiB | 476,4 MiB |
| Regionalindex und Archiv nach dem Import | 514,6 MiB | 436,1 MiB |
| Flussgruppen | 450,1 MiB | 444,3 MiB |
| Katalogphase | 466,3 MiB | 447,6 MiB |
| Nach Katalogende | 462,7 MiB | 465,5 MiB |
| Gesamtspitze | 521,3 MiB | 476,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.629,4 s | 1.636,6 s |

Der Grenzprozess erreichte mit seinen Eltern 248,3 MiB, die vorgelagerte
PBF-Auswahl 344,7 MiB. Der Regionalprozess allein meldete 382,9 statt
461,8 MiB maximalen RSS. Die Archivvorbereitung dauerte 122,8 statt
118,4 s. Die höchste gemeinsame Stichprobe lag beim Regionalimport nach
82,68 s und damit 23,6 MiB unter dem Ziel. Ein einzelner Lauf schließt
kurze Spitzen zwischen den Stichproben oder Schwankungen nicht aus.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber regtags4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Strukturprüfung und Statuswerte sind gleich. 39.434 Flüsse
wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null.

### Temporäre Knotenreferenzen der PBF-Auswahl freigeben (importpages)

Die native Auswahl sammelt bis zu 65.536 Knoten-IDs im Speicher. Bei
größeren Listen schreibt sie die IDs blockweise in eine anonyme Datei
und sortiert und dedupliziert sie in der Dateiabbildung. Nach der letzten
Knotengruppe wird diese Abbildung freigegeben. Eine spätere Knotengruppe
in unsortierten Eingaben bleibt berücksichtigt. Das Sortieren berührt
weiterhin die ganze Liste. Die Datei benötigt acht Bytes pro Referenz
einschließlich Duplikaten.

Isolierter Regionalimport mit denselben vorgefilterten Daten aus Bayern
und Österreich. Die vier Läufe erfolgten nach der Kompilierung in der
Reihenfolge Referenz, neue Version, Referenz, neue Version.

| Messwert | Referenz | Neue Version |
| --- | ---: | ---: |
| RSS direkt nach PBF-Import | 409,5 / 409,3 MiB | 354,1 / 354,0 MiB |
| Belegter Heap nach Gruppierung | 306,0 MiB | 306,0 MiB |
| RSS-Maximum des Importprozesses | 429,7 / 428,2 MiB | 374,8 / 375,6 MiB |
| Zeit bis zum Ende der Aufteilung | 9,7 / 9,8 s | 9,8 / 9,9 s |

Ein verworfener Versuch mit kompakteren Weglisten senkte den belegten
Heap um 16 MiB, erhöhte aber das RSS-Maximum auf 438,8 bzw. 438,4 MiB.
Ein Referenzlauf parallel zur Kompilierung ist aus der Tabelle ausgenommen.

Der Vergleich des zweiten Laufpaars ergab identische Koordinaten,
Gruppen, Quelldatensätze, Dateipositionen, dekodierte Snapshot-Daten,
Strukturprüfung und Auswahl der 39.436 Flussziele. Ausgenommen waren
Laufzeiten und die vom jeweiligen ausführbaren Programm abhängigen
Cache-Signaturen. Die Messung umfasst keinen neuen Vollbuild.

### Vollbuild nach Auslagerung der Knotenreferenzen (importfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei coordpages4. Die 7.046 Stichproben summieren den RSS des gesamten
Prozessbaums mit 200 ms Pause zwischen den Messungen.

| Phase | coordpages4 | importfull4 |
| --- | ---: | ---: |
| PBF-Auswahl und Gebietsgrenzen | 344,7 MiB | 273,5 MiB |
| Regionalimport | 476,4 MiB | 421,2 MiB |
| Regionalindex und Archiv nach dem Import | 436,1 MiB | 417,2 MiB |
| Flussgruppen | 444,3 MiB | 498,3 MiB |
| Katalogphase | 447,6 MiB | 465,2 MiB |
| Nach Katalogende | 465,5 MiB | 464,8 MiB |
| Gesamtspitze | 476,4 MiB | 498,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.636,6 s | 1.634,5 s |

Der Importprozess allein meldete 380,6 statt 434,8 MiB maximalen RSS.
Die Gesamtspitze lag nach 306,56 s bei Gruppe 259 mit der Donau.
Zu diesem Zeitpunkt belegten der Modellprozess 125,0 und der
Flussprozess 358,3 MiB. Bei der höchsten Stichprobe derselben Gruppe
im Referenzlauf waren es 92,0 und 334,1 MiB. Der Abstand zum Ziel von
500 MiB betrug nur 1,7 MiB. Angesichts der Schwankungen und möglicher
kurzer Spitzen zwischen den Messungen ist diese Reserve zu klein, um
eine verlässliche Obergrenze abzuleiten.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber coordpages4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Statuswerte sind gleich.
39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

### Gebietsabfragen großer Flüsse vor der Donau auslagern (danuberss)

Der Modellprozess gab die Daten großer Flüsse nach der Veröffentlichung
frei. Der Allocator behielt aber Speicher für spätere Aufrufe. Im
Referenzlauf stieg der reservierte Heap bei Gruppe 12 von 41,4 auf
73,4 MiB und bei Gruppe 225 von 73,4 auf 85,4 MiB. Nach der jeweiligen
Gruppe waren nur 12,5 und 12,8 MiB belegt.

Bei vorbereitetem Gebietsarchiv läuft die Gebietsanreicherung ab 256 KiB
Fluss-JSON vor der Anreicherung in einem eigenen Prozess. Die Schwelle
ist eine Heuristik. Für neun der 1.036 Flussziele öffnete der Kindprozess
das temporäre Archiv im Build-Verzeichnis, verglich die Quellsignatur
und prüfte die SHA-256 der Flussdatei. Er baut den räumlichen Index aus
den Begrenzungsrahmen erneut auf und lädt die benötigten Polygone. Der
Prozess endet vor der SVG-Erzeugung.

Der Test mit Bayern und Österreich umfasst die ersten 259 Gruppen mit
vier Workern und vier Zielen je Gruppe. Die Tabelle zeigt das Laufpaar
ohne gleichzeitige Kompilierung oder Tests. Die ersten drei Werte
stammen aus dem Modellprozess nach Freigabe der Archivseiten direkt
vor dem Start der Donau-Gruppe.

| Messwert | Referenz | Neu |
| --- | ---: | ---: |
| Belegter Heap | 13,1 MiB | 13,1 MiB |
| Reservierter Heap | 89,4 MiB | 61,4 MiB |
| RSS | 91,9 MiB | 60,0 MiB |
| Höchste RSS-Summe von Modell- und Flussprozess in Gruppe 259 | 443,0 MiB | 407,1 MiB |
| Zeit bis zur letzten Stichprobe | 192,0 s | 191,3 s |

Die höchste gemeinsame Stichprobe von Modell- und Gebietsprozess lag
bei 153,8 MiB. Im ersten Laufpaar mit paralleler Kompilierung bei der
Referenz und Integrationstests während der neuen PBF-Auswahl betrug
die Spitze in Gruppe 259 dagegen 409,9 bzw. 410,0 MiB. Der Test hat
ein kleineres Archivverzeichnis als der Vollbuild. Die 125,0 MiB des
Modellprozesses im letzten Vollbuild lassen sich damit nur teilweise
erklären. Ein neuer Vollbuild steht aus.

Alle 3.105 Flussdateien sind bytegleich. Flussfakten, Gebietsverzeichnis,
Strukturprüfung und Statuswerte stimmen überein. Q1644 bleibt der einzige
Fehler. Alle Zähler in `retained_after` sind null.

### Vollbuild mit ausgelagerten Gebietsabfragen (enrichfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei importfull4. Für 49 Flüsse lief die Gebietsanreicherung in einem
eigenen Prozess. Die 7.084 Stichproben summieren den RSS des gesamten
Prozessbaums mit 200 ms Pause zwischen den Messungen.

| Phase | importfull4 | enrichfull4 |
| --- | ---: | ---: |
| PBF-Auswahl und Gebietsgrenzen | 273,5 MiB | 285,9 MiB |
| Regionalimport | 421,2 MiB | 417,2 MiB |
| Regionalindex und Archiv nach dem Import | 417,2 MiB | 410,6 MiB |
| Flussgruppen | 498,3 MiB | 461,4 MiB |
| Ausgelagerte Gebietsabfragen | – | 207,5 MiB |
| Katalogphase | 465,2 MiB | 461,2 MiB |
| Nach Katalogende | 464,8 MiB | 481,1 MiB |
| Gesamtspitze | 498,3 MiB | 481,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.634,5 s | 1.639,1 s |

In beiden Läufen erreichte Gruppe 259 mit der Donau die höchste
Stichprobe der Flussgruppen. Dabei sank der RSS des Modellprozesses
von 125,0 auf 88,9 MiB und der des Flussprozesses von 358,3 auf
349,4 MiB. Die Gesamtspitze lag diesmal bei der HTML-Erzeugung.
Der Abschlussprozess allein meldete dort 466,6 MiB maximalen RSS.
Der Abstand der höchsten gemeinsamen Stichprobe zum Ziel betrug
18,9 MiB. Zwischen den Stichproben und in weiteren Läufen sind
höhere Werte möglich.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber importfull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Statuswerte sind gleich.
39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

### HTML-Seiten ohne JSON-Zwischenschritt erzeugen (htmlrss)

Der native Website-Build übergibt die vorbereiteten Seiten und Vorlagen
direkt als Rust-Strukturen. Für die Übernahme aus dem temporären
Verzeichnis sammelt er nur die Pfade. Das abschließende Dateiverzeichnis
des Builds erfasst weiterhin Größen und SHA-256. Der separate Aufruf
`--seo-html` liefert wie bisher die sortierte Dateiliste mit Größen und
Prüfsummen. Das Gewässerverzeichnis sammelt die Links in einem Textpuffer
und gibt ihn vor dem Statistikaufbau frei.

Der isolierte Release-Test verwendet den HTML-Abschnitt der nativen
Website-Erzeugung mit Manifest, Vorlagen und Gewässerdaten aus enrichfull4.
Er umfasst 48.139 Katalogeinträge, die Sortierung, die Seitenerzeugung
und die Übernahme ins Zielverzeichnis. Die Vergleichsläufe verwendeten
dieselben festen Versionswerte für Stylesheet und Favicon.

| Messwert | Vorher | Nachher |
| --- | ---: | ---: |
| RSS zu Beginn des HTML-Abschnitts | 38,3 MiB | 38,2 MiB |
| Maximaler RSS des Testprozesses | 131,4 MiB | 68,6 MiB |
| Belegter Heap nach Übernahme | 41,7 MiB | 4,2 MiB |
| Laufzeit des HTML-Abschnitts | 11,05 s | 10,57 s |

Alle 48.144 HTML-Dateien und die URL-Liste für die Sitemap waren
bytegleich. Ein weiterer Lauf mit den tatsächlichen Asset-Versionen
von enrichfull4 ergab 66,1 MiB maximalen RSS und stimmte bei allen
48.144 Seiten byteweise mit diesem Vollbuild überein.

Die Messung enthält weder den vorherigen Objektindex noch die übrigen
Phasen im Abschlussprozess. Die Einsparung von 62,8 MiB im isolierten
Test lässt sich daher nicht direkt von der Gesamtspitze abziehen.

### Objektindex blockweise schreiben und Website im Vollbuild prüfen (objfull4)

Der native Website-Build übergibt die Dateidaten je Eintrag direkt an
den Objektindex. Für jede der 256 Teildateien puffert der Index bis zu
256 Zuordnungen mit je 16 Bytes. Volle Blöcke schreibt er gemeinsam in
eine anonyme temporäre Datei. Neben bis zu 1 MiB für diese Puffer bleiben
Fluss-IDs und Blockpositionen im Speicher. Zur Ausgabe lädt er jeweils
eine Teildatei, sortiert die Objektschlüssel und entfernt doppelte
Flusszuordnungen. Der Platzbedarf auf dem temporären Datenträger wächst
mit der Anzahl der Zuordnungen.

Der isolierte Release-Vergleich verwendet die 48.139 Einträge und
Modelldateien von enrichfull4. Beide Versionen starteten den Indexaufbau
mit 36,9 MiB RSS. Die Reihenfolge war zunächst Referenz und neue Version,
danach umgekehrt. Alle 256 Teildateien waren in jedem Lauf bytegleich
mit dem veröffentlichten Index.

| Objektindex im isolierten Prozess | Referenz | Neu |
| --- | ---: | ---: |
| Maximaler RSS bis zum Ende des Indexaufbaus | 132,2 / 132,3 MiB | 43,8 / 43,5 MiB |
| Laufzeit | 21,89 / 10,88 s | 11,25 / 11,14 s |

Die stark abweichende erste Laufzeit der Referenz erlaubt keine Aussage
über einen Geschwindigkeitsgewinn.

Der Vollbuild enthält zusätzlich die direkte HTML-Erzeugung aus htmlrss.
Bayern und Österreich, vier Worker und vier Ziele je Gruppe wie bei
enrichfull4. Die 7.069 Stichproben summieren den RSS des Prozessbaums
mit 200 ms Pause zwischen den Messungen.

| Phase | enrichfull4 | objfull4 |
| --- | ---: | ---: |
| PBF-Auswahl und Gebietsgrenzen | 285,9 MiB | 308,7 MiB |
| Regionalimport | 417,2 MiB | 440,1 MiB |
| Regionalindex und Archiv nach dem Import | 410,6 MiB | 436,2 MiB |
| Flussgruppen | 461,4 MiB | 488,6 MiB |
| Ausgelagerte Gebietsabfragen | 207,5 MiB | 240,5 MiB |
| Katalogphase | 461,2 MiB | 445,9 MiB |
| Nach Katalogende | 481,1 MiB | 334,9 MiB |
| Gesamtspitze | 481,1 MiB | 488,6 MiB |
| Laufzeit ab Shell-Aufruf | 1.639,1 s | 1.633,1 s |

Beim Start des Objektindex belegte der Abschlussprozess allein bereits
321,6 statt 366,3 MiB. Sein bis zum Ende der HTML-Erzeugung gemeldeter
Höchstwert lag bei 322,3 statt 466,6 MiB. Die Differenz im Vollbuild
enthält auch Schwankungen der vorherigen Phasen und der Speicherbelegung.

Die höchste Stichprobe lag nach 304,26 s bei Gruppe 259 mit der Donau,
11,4 MiB unter dem Ziel. Modell- und Flussprozess belegten 88,6 und
353,6 MiB. Die übrigen Prozesse belegten zusammen 46,4 statt 23,1 MiB
bei der jeweiligen Donau-Spitze. Die Website-Erzeugung beginnt erst
nach den Flussgruppen. Kurze Spitzen zwischen Messpunkten bleiben möglich.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber enrichfull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Statuswerte sind gleich.
39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

## Donau-Gruppe 259 – Seitenarme und GeoJSON

Nach der Pfadsuche kopiert der Stapellauf nur gerichtete Kanten der
Kandidaten und ihrer Alternativen samt Herkunftsdaten. Die separate
Graphschnittstelle liefert weiterhin alle Kanten in derselben Reihenfolge.
Bei Q1653 sinkt der belegte Heap nach der Gruppierung von 169,3 auf
141,4 MiB und nach der Metadatenabfrage von 171,7 auf 143,8 MiB.

Beim reinen GeoJSON-Dateiexport wird jedes Feature einzeln in den
UTF-8-Puffer geschrieben und danach freigegeben. Koordinaten werden
direkt angehängt. Die kodierte Datei bleibt für die Größenprüfung,
das Schreiben und die SHA-256-Berechnung im Speicher.

Für den Vergleich wurde die Modellphase mit Gebietsabfragen nur für
Q1652234, Q1653, Q1653818 und Q1658711 ausgeführt. Gemessen wurde das
vom isolierten Flussprozess gemeldete RSS-Maximum. Die Werte sind
nicht direkt mit Stichproben des gesamten Vollbuilds vergleichbar.

| Variante | Lauf 1 | Lauf 2 |
| --- | ---: | ---: |
| Referenz | 360,5 MiB | 360,4 MiB |
| Nur gefilterte Kanten | 373,6 MiB | 356,3 MiB |
| Gefilterte Kanten und neuer Export | 353,1 MiB | 355,1 MiB |

Beim zweiten Lauf mit ausschließlich gefilterten Kanten lief parallel
ein Compiler. Mit beiden Änderungen lag der RSS am Messpunkt `result`
bei 227,1 und 229,1 statt jeweils 269,1 MiB. Die gemeinsame Spitze
von Modell- und Flussprozess in den Stichproben lag bei 378,6 und
381,3 statt 379,3 und 379,4 MiB. Damit ist für beide Prozesse zusammen
noch keine zuverlässige Verbesserung belegt.

Alle zwölf Flussdateien waren in allen sechs Läufen bytegleich.
Die verglichenen Berichtsfelder einschließlich Strukturprüfung und
Flussstatus stimmten überein. Alle Zähler in `retained_after` waren null.

## Vollbuild nach der Donau-Optimierung (danufull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei objfull4. Die 7.011 Stichproben summieren den RSS des Prozessbaums
mit jeweils 200 ms Pause. Kurze Spitzen zwischen Messpunkten sind möglich.

| Messwert | objfull4 | danufull4 |
| --- | ---: | ---: |
| Flussgruppen | 488,6 MiB | 439,6 MiB |
| Katalogphase | 445,9 MiB | 464,5 MiB |
| Nach Katalogende | 334,9 MiB | 415,1 MiB |
| Gesamtspitze | 488,6 MiB | 464,5 MiB |
| Reserve zu 500 MiB | 11,4 MiB | 35,5 MiB |
| Laufzeit ab Shell-Aufruf | 1.633,1 s | 1.626,6 s |

Nach 1.357,07 s entfielen 394,8 MiB auf den Katalogprozess und
55,3 MiB auf den Abschlussprozess. Bei der höchsten Stichprobe der
Donau-Gruppe belegte der Flussprozess 347,3 statt 353,6 MiB.
Sein separat gemeldetes Maximum lag bei 355,5 statt 355,7 MiB,
sein RSS am Gruppenende bei 241,0 statt 279,1 MiB. Der Großteil der
Differenz bei Gruppe 259 entfällt auf die übrigen Prozesse. Die
24,1 MiB niedrigere Gesamtspitze lässt sich daher nicht allein
der Änderung an Seitenarmen und GeoJSON zuschreiben.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber objfull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Flussstatus sind gleich.
39.434 Flüsse wurden erzeugt. Q1644 und Q20826111 fehlen weiterhin
die Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

## Kompakte Flussdaten für die Gewässerpolygone (catrivers)

Der native Katalogprozess verwirft jedes Fluss-Feature unmittelbar
nach der Übernahme von Kennung, Name, Weg-IDs und Begrenzungsrahmen.
Die Geometrie liegt weiterhin in der temporären Datei. Die Auswahl der
Gewässer und der räumliche Index verwenden dieselben Begrenzungsrahmen.
Nach dem Indexaufbau wird der Vektor der Rahmen freigegeben. Nach der
Polygonphase werden auch Flussdaten und erfolgreiche IDs freigegeben.

Der isolierte Vergleich verwendet denselben Regionaldatenbestand und
dieselben Flussdateien für Bayern und Österreich. Je ein Release-Lauf
pro Variante, zuerst die Referenz. Die Werte sind RSS des Katalogprozesses.

| Messpunkt | Referenz | Kompakte Flussdaten |
| --- | ---: | ---: |
| Vor der Flussauswahl | 233,3 MiB | 234,4 MiB |
| Nach der Eingabeaufbereitung | 304,9 MiB | 267,0 MiB |
| Nach dem Aufbau des Geometrieindex | 338,2 MiB | 293,1 MiB |
| Maximum bis Ende der Polygonphase | 366,6 MiB | 311,5 MiB |

Alle 26.116 Dateien für 8.705 Gewässer sowie catalogue.geojson und
manifest.json waren nach SHA-256 bytegleich. Die gemessene Differenz
von 55,1 MiB ist keine Prognose für den gesamten Prozessbaum. Die
RSS-Werte hängen auch von der Speicherfreigabe des Betriebssystems ab.

## Vollbuild mit kompakten Flussdaten (catriverfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei danufull4. Insgesamt 7.067 RSS-Stichproben des Prozessbaums mit
jeweils 200 ms Pause. Kurze Spitzen zwischen Messpunkten sind möglich.

| Messwert | danufull4 | catriverfull4 |
| --- | ---: | ---: |
| Regionalimport | 409,6 MiB | 415,5 MiB |
| Flussgruppen | 439,6 MiB | 454,1 MiB |
| Katalogphase | 464,5 MiB | 389,2 MiB |
| Gesamtspitze | 464,5 MiB | 454,1 MiB |
| Reserve zu 500 MiB | 35,5 MiB | 45,9 MiB |
| Laufzeit ab Shell-Aufruf | 1.626,6 s | 1.633,2 s |

Der Katalogprozess allein startete die Flussauswahl mit 237,7 statt
238,1 MiB. Nach der Eingabeaufbereitung belegte er 275,7 statt 344,1 MiB,
nach dem Geometrieindex 301,8 statt 370,3 MiB. Das gemeldete Maximum
sank von 395,8 auf 325,6 MiB bei der Polygonberechnung.

Die höchste Stichprobe lag nach 308,34 s bei Gruppe 259 mit der Donau.
Der Modellprozess belegte 95,1 statt 78,0 MiB, der Flussprozess
344,1 statt 347,3 MiB. Diese Phase liegt vor der Katalogerzeugung.
Die Einsparung im Katalog senkte daher die gemessene Gesamtspitze
nur um 10,4 MiB.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber danufull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Flussstatus blieben
gleich. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein. Alle Zähler in `retained_after` sind null.

## Wegverknüpfungen je Fluss aus dem Regionalarchiv lesen (linkspool4)

Der Regionalprozess schreibt zu jeder verknüpften Weg-ID die Position
des Zielflusses in der gemeinsam übergebenen Flussliste. Er gibt die
regionale Zuordnungstabelle vor der Übergabe frei. Der Modellprozess
liest nur die Verknüpfungen der aktuell zu berechnenden Flüsse und
sortiert sie nach Weg-ID. Gleiche Wege erscheinen einmal je Gruppe.
Der zusätzliche Platz im temporären Archiv beträgt acht Bytes je
Verknüpfung, im Vollbuild insgesamt 10,3 MiB.

Die ersten 259 Gruppen allein enthalten ausschließlich Q-Kennungen.
Die 3.105 Flussdateien waren bytegleich, aber der kleine Vergleich
erfasst keine W-Ziele. Der folgende Vollbuild umfasst alle 39.436
Ziele in Bayern und Österreich mit vier Workern und vier Zielen je
Gruppe. Die 7.260 RSS-Stichproben des Prozessbaums haben jeweils
200 ms Pause. Kurze Spitzen zwischen Messpunkten sind möglich.

| Messwert | catriverfull4 | linkspool4 |
| --- | ---: | ---: |
| Modellprozess nach Archivübernahme | 38,1 MiB | 31,7 MiB |
| Modellprozess bei der Donau-Spitze | 95,1 MiB | 82,9 MiB |
| Flussprozess bei der Donau-Spitze | 344,1 MiB | 344,7 MiB |
| Regionalimport, Prozessbaum | 415,5 MiB | 411,4 MiB |
| Katalogphase, Prozessbaum | 389,2 MiB | 395,8 MiB |
| Gesamtspitze bei Gruppe 259 | 454,1 MiB | 444,4 MiB |
| Reserve zu 500 MiB | 45,9 MiB | 55,6 MiB |
| Laufzeit ab Shell-Aufruf | 1.633,2 s | 1.677,2 s |

Die beiden Einzelläufe erlauben keine genaue Zuordnung der 44 s
Mehrzeit oder der gesamten RSS-Differenz zur Änderung. Alle 337.660
Dateien stimmen in Größe und SHA-256 mit dem Bericht überein. Gegenüber
catriverfull4 änderten sich nur die Zeitstempel in Impressum und
Statistik. Strukturprüfung und Flussstatus blieben gleich. Bei Q1644
und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmt mit dem Bericht überein. Alle Zähler in `retained_after` sind null.

## Kompakte Verweise auf ausgelagerte Knotenlisten (importways)

Ein Weg speichert die Anfangs- und Endposition seiner Knotenliste
innerhalb eines Blocks als 32-Bit-Werte. Die Dateiposition bleibt
64 Bit breit. Das Ende einer ausgelagerten Liste ist immer größer als
null. Leere Listen und Listen, deren Ende außerhalb des darstellbaren
Bereichs liegt, bleiben im Heap. Dort benötigt die Liste eine zusätzliche
Allokation für Zeiger und Länge. Ihr Datenpuffer hat keine Reserve für
weitere Einträge.

Auf megatherium belegt der Verweis damit 16 statt 24 Bytes. Allein
die kleineren Positionsfelder änderten die Größe des Rust-Datentyps
noch nicht. Die Einsparung entsteht durch die Kombination mit der
separat gespeicherten Länge und dem von null verschiedenen Blockende.

Isolierter Regionalimport für Bayern und Österreich mit 956.107 Wegen.
Reihenfolge der Release-Läufe war Referenz, neue Version, neue Version,
Referenz. Keine parallele Kompilierung während der Messung.

| Messwert | Referenz | Kompakte Verweise |
| --- | ---: | ---: |
| Heap nach der Gruppierung | 306,0 MiB | 290,0 MiB |
| Heap nach Aufteilung der Quelldaten | 186,4 MiB | 170,4 MiB |
| RSS-Maximum des Importprozesses | 376,0 / 376,3 MiB | 360,0 / 357,0 MiB |

Beide Laufpaare ergaben gleiche Koordinaten, Gruppen, Quelldatensätze,
Dateipositionen, dekodierte Snapshot-Daten, Strukturprüfung und Auswahl
der 39.436 Flussziele. Laufzeiten und die vom ausführbaren Programm
abhängigen Cache-Signaturen waren vom Vergleich ausgenommen.

Im separaten Test der vier Flüsse aus Gruppe 259 belegte der Flussprozess
nach dem Laden der Donau 86,6 statt 86,5 MiB Heap. Eine Zwischenversion
mit vergrößerbarem Puffer hatte 87,7 MiB benötigt. Das RSS-Maximum lag
im einzelnen Vergleich bei 345,3 statt 350,2 MiB. Alle zwölf Dateien
waren bytegleich, alle Freigabezähler null. Eine Aussage über die Spitze
des gesamten Vollbuilds lässt sich daraus noch nicht ableiten.

## Vollbuild mit kompakten Verweisen auf Knotenlisten (wayfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei linkspool4. Die 7.257 Stichproben summieren den RSS des Prozessbaums
mit 200 ms Pause zwischen den Messungen. Kurze Spitzen zwischen den
Messpunkten sind möglich.

| Prozessbaum je Phase | linkspool4 | wayfull4 |
| --- | ---: | ---: |
| Regionalimport | 411,4 MiB | 422,8 MiB |
| Regionalindex und Archiv nach dem Import | 404,5 MiB | 392,4 MiB |
| Flussgruppen | 444,4 MiB | 450,0 MiB |
| Katalogphase | 395,8 MiB | 366,5 MiB |
| Nach Katalogende | 409,3 MiB | 395,3 MiB |
| Gesamtspitze | 444,4 MiB | 450,0 MiB |
| Reserve zu 500 MiB | 55,6 MiB | 50,0 MiB |
| Laufzeit ab Shell-Aufruf | 1.677,2 s | 1.672,7 s |

Der Importprozess selbst meldete 366,0 statt 381,9 MiB maximalen RSS,
der Indexprozess 367,8 statt 380,5 MiB. Bei der jeweils höchsten
Importstichprobe belegten die übrigen Prozesse 56,9 statt 29,8 MiB.

Die Gesamtspitze lag nach 312,31 s bei Gruppe 259 mit der Donau.
Dabei belegte der Flussprozess 347,9 statt 344,7 MiB, der Modellprozess
81,8 statt 82,9 MiB. Das vom Flussprozess selbst gemeldete Maximum
lag bei 348,5 statt 349,8 MiB. Die Messung bestätigt die Einsparung
im Regionalimport selbst. Eine niedrigere Gesamtspitze ist nicht belegt.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber linkspool4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Flussstatus blieben
gleich. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein. Alle Zähler in `retained_after` sind null.

## Donau unter 300 MiB im isolierten Flussprozess (danuslim)

Der Stapellauf sammelt gerichtete Segmente in Wegreihenfolge und plant
Kanalumkehrungen vor der Pfadsuche. Ohne die Hauptlaufknoten werden die
zusammenhängenden Teilgraphen bestimmt. Für die Suche bleiben alle
Teilgraphen erhalten, die sowohl einen Abzweig vom Hauptlauf als auch
einen Rückweg haben können. Dabei zählen ursprüngliche und geplante
Kanalrichtungen. Die Suche behält auch Sackgassen innerhalb dieser
Teilgraphen bei, damit sich die Reihenfolge bei gleichen Entfernungen
nicht ändert. Die separate Graphschnittstelle liefert alle Kanten.

Die Prüfung von Gewässerdurchfahrten greift auf vorhandene Koordinaten
zu und hält nur die Punkte des Pfads und der aktuell geprüften Ringe.
Durchfahrtspläne bleiben bis zur jeweiligen Verarbeitung typisiert.
Hauptlauf, direkte Zweige und alternative Routen übernehmen nur die
jeweils benötigten Kanten. Für W-Kennungen werden nur Wege mit dem
normalisierten Namen des bezeichneten Wegs gruppiert. Die kleinste
Weg-ID der zusammenhängenden Gruppe muss weiterhin zur Kennung passen.

Je zwei isolierte Läufe der Gruppe Q1652234, Q1653, Q1653818 und
Q1658711 mit Gebietsabfragen. Während des ersten Referenzlaufs lief
die Bereinigung älterer Messausgaben. Die übrigen drei Läufe fanden
ohne Bereinigung oder gleichzeitige Kompilierung statt.

| Messwert | Referenz | Neue Version |
| --- | ---: | ---: |
| Belegter Heap nach der Seitenarmsuche | 207,6 / 207,6 MiB | 143,2 / 143,2 MiB |
| Maximales RSS des Flussprozesses | 350,8 / 344,5 MiB | 288,3 / 292,2 MiB |
| Höchste gemeinsame Stichprobe von Modell- und Flussprozess | 375,9 / 365,7 MiB | 314,0 / 318,5 MiB |

Alle zwölf Dateien der Gruppe waren bytegleich. Die verglichenen
Berichtsfelder einschließlich Strukturprüfung und Flussstatus waren
gleich. Alle Freigabezähler waren null. Der Modellprozess hält bei
dieser Auswahl ein kleineres Regionalarchivverzeichnis als beim
Vollbuild. Die Messung belegt daher keine neue Gesamtspitze für den
vollständigen Build von Bayern und Österreich.

Der zusätzliche Vergleich für W158782566, W30050093, W100508102 und
W26329666 ergab zwölf weitere bytegleiche Dateien, gleiche Berichtsfelder
und Freigabezähler von null. Die Tests vergleichen außerdem 1.024 kleine
gerichtete Graphen mit und ohne ausgeschlossenen Empfängerknoten.

Bei der Bereinigung wurden in importfull4, enrichfull4, objfull4,
danufull4 und catriverfull4 jeweils 337.660 Ausgabedateien nach Prüfung
von Größe und SHA-256 entfernt. Die Berichte und Messprotokolle bleiben
erhalten. Als vollständige Referenzen bleiben linkspool4 und wayfull4.

## Vollbuild nach der Optimierung der Seitenarmsuche (danuslimfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei wayfull4. Die 6.904 Stichproben summieren den RSS des Prozessbaums
mit 200 ms Pause zwischen den Messungen. Kurze Spitzen können fehlen.

| Prozessbaum je Phase | wayfull4 | danuslimfull4 |
| --- | ---: | ---: |
| Regionalimport | 422,8 MiB | 425,9 MiB |
| Regionalindex und Archiv nach dem Import | 392,4 MiB | 423,7 MiB |
| Flussgruppen | 450,0 MiB | 405,7 MiB |
| Katalogphase | 366,5 MiB | 316,1 MiB |
| Nach Katalogende | 395,3 MiB | 385,7 MiB |
| Gesamtspitze | 450,0 MiB | 425,9 MiB |
| Reserve zu 500 MiB | 50,0 MiB | 74,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.672,7 s | 1.592,0 s |

Der Flussprozess der Donaugruppe 259 meldete 296,8 statt 348,5 MiB
maximalen RSS. Bei der höchsten Stichprobe der Flussgruppen nach
294,06 s entfielen 89,6 MiB auf den Modellprozess und 19,3 MiB auf
die übrigen Prozesse neben dem Flussprozess.

Die Gesamtspitze lag nach 85,97 s beim Regionalimport. Davon entfielen
366,9 MiB auf den Importprozess und 59,0 MiB auf die übrigen Prozesse.
Auch der Aufbau des Regionalarchivs und die Donaugruppe überschritten
im Prozessbaum 400 MiB. Der Indexprozess selbst meldete maximal
370,5 statt 367,8 MiB. Die Änderung der gemeinsamen Spitze dieser
Phase lässt sich daher nur zum Teil durch den Indexprozess erklären.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber wayfull4 änderten sich nur die Build-Zeitstempel
in Impressum und Statistik. Strukturprüfung und Flussstatus blieben
gleich. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein. Alle Zähler in `retained_after` sind null.

## Aufgeteilte Wegtabelle im Import und Regionalarchiv (wayparts)

Die Weg-ID bestimmt über den euklidischen Rest bei Division durch neun
die zuständige Teiltabelle. Beim Wachstum muss jeweils nur diese Tabelle
umkopiert werden. Bei 956.107 Wegen in Bayern und Österreich bleiben die
einzelnen Tabellen unter der nächsten Kapazitätsgrenze. Der Effekt hängt
von Anzahl und Verteilung der IDs ab. Das JSON-Format bleibt eine
einzelne Zuordnung von ID zu Weg. Beim Einlesen werden die Einträge
direkt auf die Tabellen verteilt.

Je zwei isolierte Läufe pro Version mit vier Workern. Der Import mit
gemeinsam vorgefilterten PBF-Dateien und Katalogübergabe lief in der
Reihenfolge Referenz, neue Version, neue Version, Referenz. Die separate
Messreihe mit direktem PBF-Import umfasst auch Index und Archiv. Bei
deren erstem Referenzlauf liefen Kompilierung und Tests parallel.

| Messwert pro Prozess | Referenz | Aufgeteilte Wegtabelle |
| --- | ---: | ---: |
| Heap nach vorgefiltertem Import | 266,08 / 266,08 MiB | 223,33 / 223,33 MiB |
| Maximales RSS beim vorgefilterten Import | 360,3 / 355,6 MiB | 320,7 / 305,8 MiB |
| Maximales RSS beim direkten Import | 392,0 / 487,0 MiB | 452,1 / 459,2 MiB |
| Heap nach dem Indexaufbau | 210,45 / 210,45 MiB | 164,71 / 164,70 MiB |
| Maximales RSS für Index und Archiv | 361,9 / 361,5 MiB | 321,0 / 321,1 MiB |

Beim direkten Import schwankt die RSS-Spitze zu stark für eine Aussage
über die Einsparung. Die Werte der Einzelprozesse belegen keine neue
Gesamtspitze für den Vollbuild.

Die Archivdaten einschließlich der Koordinaten waren im ersten Paar
bytegleich. Im Verzeichnis für 39.436 Ziele unterschieden sich nur
Zeitangaben, Speicherschätzung und Cache-Schlüssel. Die vier
Katalogübergaben bestanden ihre SHA-256-Prüfung. Koordinaten und
Gruppen stimmten byteweise überein, die JSON-Metadaten nach Sortierung
der Objektschlüssel ebenfalls. Der neue Test prüft unter anderem
negative IDs, Ersetzung und Austausch mit der bisherigen Wegtabelle.

## Vollbuild mit aufgeteilter Wegtabelle (waypartsfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe wie
bei danuslimfull4. Die 7.007 Stichproben summieren den RSS des
Prozessbaums mit 200 ms Pause zwischen den Messungen.

| Prozessbaum je Phase | danuslimfull4 | waypartsfull4 |
| --- | ---: | ---: |
| Regionalimport | 425,9 MiB | 377,5 MiB |
| Regionalindex und Archiv nach dem Import | 423,7 MiB | 349,2 MiB |
| Flussgruppen | 405,7 MiB | 396,3 MiB |
| Katalogphase | 316,1 MiB | 362,8 MiB |
| Nach Katalogende | 385,7 MiB | 384,4 MiB |
| Gesamtspitze | 425,9 MiB | 396,3 MiB |
| Laufzeit ab Shell-Aufruf | 1.592,0 s | 1.637,2 s |

Der Importprozess meldete maximal 324,8 statt 367,1 MiB, der
Indexprozess 326,3 statt 370,5 MiB. Bei der höchsten Stichprobe
während des Index- und Archivaufbaus belegten die übrigen Prozesse
22,8 statt 53,2 MiB.

Die höchste Summe lag nach 298,58 s bei der Donaugruppe 259.
Davon entfielen 299,5 MiB auf den Flussprozess und 81,3 MiB auf
den Modellprozess. Der Flussprozess selbst meldete maximal 300,4
statt 296,8 MiB. Damit lag er knapp über dem Einzelziel von 300 MiB.
Die gemessene Gesamtspitze blieb 3,7 MiB unter 400 MiB. Kurze Spitzen
zwischen den Messpunkten und Schwankungen bei weiteren Läufen sind
bei dieser Reserve relevant.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber danuslimfull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Flussstatus blieben
gleich. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht
überein. Alle Zähler in `retained_after` sind null.

## Große SVGs im eigenen Prozess erzeugen (areapause)

Im isolierten Stapelbetrieb läuft die SVG-Erzeugung ab 256 KiB
Fluss-JSON vor der Gebietsanreicherung in einem eigenen Prozess.
Die Größe dient als Näherung für den Aufwand der Darstellung.
Der Modellprozess überträgt Modell und Auftrag gepuffert über die
Standardeingabe. Der Kindprozess kann das übernommene Modell direkt
für die Darstellung bearbeiten. Die temporären Daten für Dokument
und Layout werden mit dem Prozess freigegeben. Bei kleineren Dateien
bleibt der bisherige Aufruf im Modellprozess erhalten.

Die ersten 259 Gruppen von Bayern und Österreich mit vier Workern,
vier Zielen je Gruppe und Gebietsabfragen. Je neun SVGs wurden
ausgelagert. Der erste Referenzlauf überschnitt sich mit der
Kompilierung und ist vom Speichervergleich ausgeschlossen. Die
übrigen Läufe erfolgten nacheinander in der Reihenfolge neue Version,
Referenz, neue Version.

| Messwert | Referenz | Neue Version |
| --- | ---: | ---: |
| Belegter Heap vor der Donaugruppe | 13,1 MiB | 13,1 / 13,1 MiB |
| Reservierter Heap vor der Donaugruppe | 65,4 MiB | 53,4 / 53,4 MiB |
| RSS des Modellprozesses vor der Donaugruppe | 57,6 MiB | 53,3 / 53,0 MiB |
| Höchste gemeinsame Stichprobe von Modell- und Flussprozess | 349,5 MiB | 345,7 / 345,3 MiB |

Die ersten drei Werte stammen vom Messpunkt direkt nach Freigabe
der Archivseiten. Der belegte Heap bleibt gleich. Die Einsparung
beim reservierten Heap schlägt sich nur teilweise im RSS nieder.
Die Auswahl hat ein kleineres Archivverzeichnis als der Vollbuild.
Ob die Spitze des gesamten Prozessbaums unter 380 MiB liegt, ist offen.

In allen vier Läufen waren die 3.105 Flussdateien bytegleich.
Flussfakten, Gebietsverzeichnis, Strukturprüfung und Statuswerte
stimmten überein. Q1644 blieb der einzige Fehler. Alle Freigabezähler
waren null. 105 ausgewählte Tests bestanden, darunter der Vergleich
der beiden SVG-Ausgaben und der Schutz der vorhandenen Datei bei
einer ungültigen SVG-Anfrage.

## Verzeichnis des Regionalarchivs je Flussgruppe (dirbatchfull4)

Der Regionalprozess schreibt die Verzeichniseinträge einschließlich
Fehlern in der Reihenfolge der Flussziele hinter die Koordinaten.
Beim Schreiben entfernt er jeden Eintrag aus seiner Tabelle. Der
Modellprozess liest vor der Prüfung von Review und Cache nur die
Einträge der aktuellen Gruppe. Er merkt sich die tatsächlich vom
JSON-Parser verbrauchten Bytes. Dadurch können Zugriffe auf andere
Teile der Datei die Leseposition für die nächste Gruppe nicht ändern.
Nach jeder Gruppe gibt er Einträge und Speicherbudget wieder frei.
Die Änderung betrifft die private Übergabe zwischen den Prozessen.

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe.
Die Referenz liegt vor der SVG-Auslagerung. 49 SVGs wurden im neuen
Lauf separat erzeugt. Die 6.894 Stichproben summieren den RSS des
Prozessbaums mit 200 ms Pause zwischen den Messungen.

| Messwert | waypartsfull4 | dirbatchfull4 |
| --- | ---: | ---: |
| Modellprozess direkt nach Archivübernahme | 31,6 MiB | 22,8 MiB |
| Modellprozess bei der Donau-Spitze | 81,3 MiB | 63,8 MiB |
| Regionalimport im Prozessbaum | 377,5 MiB | 378,6 MiB |
| Regionalindex und Archiv im Prozessbaum | 349,2 MiB | 381,1 MiB |
| Flussgruppen im Prozessbaum | 396,3 MiB | 372,0 MiB |
| Katalogphase im Prozessbaum | 362,8 MiB | 380,7 MiB |
| Nach Katalogende im Prozessbaum | 384,4 MiB | 408,2 MiB |
| Gesamtspitze | 396,3 MiB | 408,2 MiB |
| Laufzeit ab Shell-Aufruf | 1.637,2 s | 1.612,3 s |

Die geschätzten Verzeichnisdaten der aktiven Gruppe lagen bei 920
bis 940 Bytes. Nach allen 9.859 Gruppen blieben jeweils 3 MiB für
die Positionen der Knoten-Tags. Der Flussprozess der Donau meldete
maximal 295,0 MiB. Der Anteil der beiden Änderungen am Rückgang
während der Flussgruppen lässt sich aus diesem Vergleich nicht trennen.

Die höchste Summe wurde bei der Installation der Website gemessen.
Der Abschlussprozess allein belegte bereits vor den Katalogkacheln
111,8 statt 91,0 MiB, nach den Kacheln 360,5 statt 341,6 MiB und
vor der Installation 391,9 statt 256,1 MiB. Er meldete maximal
395,3 MiB. Eine Senkung der Gesamtspitze ist nicht belegt.

Alle 337.660 Dateien stimmen in Größe und SHA-256 mit dem Bericht
überein. Gegenüber waypartsfull4 änderten sich nur die Zeitstempel in
Impressum und Statistik. Strukturprüfung und Flussstatus blieben
gleich. 39.434 Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen
weiterhin Hauptflusskanten. CLI-Statistik und Bericht stimmen überein.
Alle Zähler in `retained_after` sind null. Neun Rust-Tests zum
Regionalarchiv und 47 ausgewählte Python-Tests bestanden.

## Browserindex aus einzelnen Manifesteinträgen (tileflow)

Für die native Veröffentlichung bleibt das Manifest als Datei geöffnet.
Der Katalog liest seine GeoJSON-Features wie bisher nacheinander und
legt die Fragmente je Kachel temporär ab. Danach wird aus jedem
Manifesteintrag eine Zeile für den Browserindex. Ein gepufferter
Schreiber ersetzt den bisherigen Index erst nach der letzten gültigen
Zeile. Für die spätere HTML-Sortierung liest die Website die benötigten
Felder direkt aus derselben Datei. Die separate Katalogschnittstelle
liefert weiterhin den vollständigen Index im Ergebnis.

Je ein isolierter Release-Test mit dem Manifest und dem Katalog aus
dirbatchfull4. Beide Testprozesse lasen anfangs den bisherigen
Browserindex für den Begrenzungsrahmen. Die Zeitmessung beginnt
danach und endet vor dem Dateivergleich.

| Kachelerzeugung und Browserindex | Vorher | Mit Einzelzeilen |
| --- | ---: | ---: |
| RSS zu Beginn | 52,6 MiB | 52,6 MiB |
| Maximales Prozess-RSS | 330,2 MiB | 67,7 MiB |
| RSS nach Ausgabe | 310,2 MiB | 67,6 MiB |
| Laufzeit | 10,46 s | 11,00 s |

Beide Läufe verarbeiteten 48.141 Features. Browserindex und alle 379
Kacheln stimmten in Dateinamen und SHA-256 mit dirbatchfull4 überein.

Die separate Wiederholung der Veröffentlichung mit den Flussdateien
von dirbatchfull4 erreichte vor den Kacheln 159,9 MiB RSS, bei der
Kachelerzeugung maximal 176,4 MiB und bis zur Installation der Website
maximal 210,9 MiB im übergeordneten Prozess. Der separate Katalogprozess
importiert in dieser Diagnose die PBF-Dateien erneut und erreichte
bereits vor der Kachelerzeugung 667,8 MiB. Der reguläre Vollbuild nutzt
einen vorbereiteten Regionalbestand. Seine neue Gesamtspitze ist offen.

Alle 337.660 Dateien der Diagnose bestanden die Größen- und SHA-256-Prüfung.
Gegenüber dirbatchfull4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Der Bericht ist abgeschlossen. Die übernommenen Fehler
für Q1644 und Q20826111 führen zum Fehlerstatus der CLI. Die geprüften
Diagnosekopien wurden entfernt, Bericht und Protokolle bleiben erhalten.
Der neue Rust-Test für leere, vollständige und abgebrochene Indexausgaben
sowie 86 ausgewählte Python-Tests bestanden.

## Vollbuild mit zeilenweisem Browserindex (tileflowfull4)

Vor der Messung waren 5,8 GiB auf dem Datenträger frei. Im Debug-Build
dieses Arbeitsverzeichnisses wurden 133 ältere Rust-Objektdateien
mit nur einem Dateiverweis entfernt. Das gab 17,6 GiB frei.
Vor dem Start waren 23 GiB verfügbar, nach der Prüfung 20 GiB.
Der Rechner hat 8 GiB RAM. Der Release-Build blieb unverändert.

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe.
Die 6.665 Stichproben summieren den RSS des Prozessbaums mit 200 ms
Pause zwischen den Messungen. Kurze Spitzen können fehlen.

| Messwert | dirbatchfull4 | tileflowfull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 378,6 MiB | 354,1 MiB |
| Regionalindex und Archiv im Prozessbaum | 381,1 MiB | 353,4 MiB |
| Flussgruppen im Prozessbaum | 372,0 MiB | 385,4 MiB |
| Katalogphase im Prozessbaum | 380,7 MiB | 383,4 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 408,2 MiB | 239,2 MiB |
| Gesamtspitze | 408,2 MiB | 385,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.612,3 s | 1.554,8 s |

Der Abschlussprozess meldete bis zum Ende der Kachelerzeugung maximal
104,3 statt 382,9 MiB und bis zur Installation der Website 143,6 statt
395,3 MiB. Nach Katalogende lag die höchste gemeinsame Stichprobe
diesmal beim Schreiben des Abschlussberichts.

Die Gesamtspitze lag nach 294,82 s bei der Donaugruppe 259. Davon
entfielen 296,7 MiB auf den Flussprozess und 73,7 MiB auf den
Modellprozess. Der Flussprozess meldete maximal 297,3 MiB. Auch die
Katalogphase lag über 380 MiB. Dort belegte der Katalogprozess bei
der höchsten Stichprobe 314,5 MiB und der Abschlussprozess 53,3 MiB.
Beide Phasen liegen vor der geänderten Kachelerzeugung.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung.
Gegenüber dirbatchfull4 änderten sich nur die Zeitstempel in Impressum
und Statistik. Strukturprüfung und Flussstatus blieben gleich. 39.434
Flüsse wurden erzeugt. Bei Q1644 und Q20826111 fehlen weiterhin
Hauptflusskanten. Die CLI-Statistik stimmt mit dem Bericht überein.
Alle Zähler in `retained_after` sind null.

## Donaugruppe und Katalog getrennt entlasten (leanboth)

Der isolierte native Flussprozess bekommt die Koordinaten der Auswahl
einmal, nach Knoten-ID adressiert. Für die Donau entfallen 1.365.461
zusätzliche IDs in der Einfügereihenfolge. Das interne Kennzeichen
`all_nodes_unordered` erlaubt der Abzweigungsberechnung, die vollständige
Tabelle direkt zu verwenden. Eine explizit leere Teilauswahl bleibt leer.
Wege und Relationen behalten ihre Reihenfolge. Die Merkmale der Nebenarme
werden über die bereits vorhandenen Knotenfolgen zugeordnet.

Der native Build erzeugt GeoJSON und Metadaten direkt aus der Auswahl.
Damit entfällt die ungenutzte JSONL-Datei mit den Rohdaten. Externe
Batch-Aufrufe erhalten die Datei weiterhin.

Der Abschlussprozess berechnet die Gewässersignatur, solange die
Dateilisten der erfolgreichen Flüsse vorliegen. Der Katalogprozess
prüft die Übergabedatei und liest für die Gewässerberechnung nur die
Fluss-IDs ein. Erst für die Veröffentlichung lädt er die Dateilisten
mit erneuter Prüfsummenprüfung.

Im isolierten Vergleich der vier Flüsse aus Gruppe 259 sank der maximale
RSS des Flussprozesses von 292,4 auf 258,1 MiB. Die gemeinsame Stichprobe
von Modell- und Flussprozess sank von 319,0 auf 282,7 MiB. Nach der
Qualitätsprüfung waren 89,0 statt 105,0 MiB auf dem Heap belegt.
Alle zwölf Ausgabedateien waren bytegleich. Flussdaten, Fehlerstatus
und Strukturprüfung stimmten überein.

## Vollbuild mit schlanker Donau- und Katalogübergabe (leanbothfull4)

Bayern und Österreich mit vier Workern und vier Zielen je Gruppe.
6.435 Stichproben summieren den RSS des Prozessbaums mit 200 ms Pause
zwischen den Messungen. Kurze Spitzen können fehlen.

| Messwert | tileflowfull4 | leanbothfull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 354,1 MiB | 350,3 MiB |
| Regionalindex und Archiv im Prozessbaum | 353,4 MiB | 352,6 MiB |
| Aktive Flussgruppen im Prozessbaum | 385,4 MiB | 338,5 MiB |
| Katalogphase im Prozessbaum | 383,4 MiB | 364,4 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 239,2 MiB | 239,1 MiB |
| Gesamtspitze | 385,4 MiB | 364,4 MiB |
| Laufzeit ab Shell-Aufruf | 1.554,8 s | 1.494,8 s |

Vor dem Start der Donaugruppe 259 erreichte der Prozessbaum bei der
Vorbereitung nach 275,06 s insgesamt 360,4 MiB. Während der Berechnung
meldete der Flussprozess maximal 262,6 statt 297,3 MiB. Der Rückgang
der gemeinsamen Spitze enthält auch die Schwankung des Modellprozesses
von 73,7 auf 61,6 MiB.

Die höchste Stichprobe lag nach 1.223,36 s in der Katalogphase.
Der Katalogprozess belegte 295,9 MiB und der Abschlussprozess 53,7 MiB.
Der Abstand zu 380 MiB betrug in diesem Lauf 15,6 MiB. Eine feste
Obergrenze lässt sich aus dieser Einzelmessung nicht ableiten.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Gegenüber
tileflowfull4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die Flussdaten aller 39.434 erzeugten Flüsse, Status und Strukturprüfung
stimmten überein. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null.

112 Integrationstests mit dem Release-Worker bestanden. Im vollständigen
Rust-Testlauf bestanden 259 Tests, sechs wurden ignoriert. Dieselben zwei
Tests wie im früheren Lauf `finqatests.log` schlugen fehl,
`square_uses_reference_runtime_power_rounding` und
`containment_follows_links_before_parent_components`.

## Begrenzter Koordinatenpuffer für Archiv und Katalog (pagedbothfull4)

Der Modellprozess liest die Koordinaten aus dem Regionalarchiv über
denselben Blockindex wie der Import. Die Tabelle liegt zwischen den
OSM-Datensätzen und dem Verzeichnis. Indexaufbau, Positionslesevorgänge
und Kopieren berücksichtigen den Start und die Länge dieses Abschnitts.
Der Puffer bleibt über Flussgruppen hinweg erhalten. Vor dem Start
einer großen Gruppe wird nur die Abbildung der OSM-Datensätze erneuert.

Auch der isolierte Katalogprozess verwendet bei dateibasierten
Koordinaten den Blockindex. Für 10.676.182 Knoten belegen Index und
128 Pufferplätze mit je 256 Einträgen zusammen 1.122.112 Bytes.
Die bisherige kompakte Tabelle belegte 87.316.186 Bytes. Der Umfang
der Koordinatendatei bleibt gleich.

Der Test mit vor- und nachgelagerten Fremddaten prüft die exakte
Kopie des Ausschnitts, konkurrierende Pufferplätze, den letzten
unvollständigen Block und die Bitmuster der Koordinaten. 26 gezielte
Rust-Tests und 112 Integrationstests mit dem Release-Worker bestanden.

Im Vollbuild für Bayern und Österreich mit vier Workern und vier Zielen
je Gruppe summieren 6.396 Stichproben den RSS des Prozessbaums mit 200 ms
Pause zwischen den Messungen. Kurze Spitzen können fehlen. Die Zeile
zur Donauvorbereitung umfasst die Stichproben zwischen den isolierten
Flussprozessen 258 und 259.

| Messwert | leanbothfull4 | pagedbothfull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 350,3 MiB | 380,9 MiB |
| Regionalindex und Archiv im Prozessbaum | 352,6 MiB | 379,8 MiB |
| Vorbereitung der Donaugruppe im Prozessbaum | 360,4 MiB | 143,6 MiB |
| Aktive Flussgruppen im Prozessbaum | 338,5 MiB | 366,5 MiB |
| Katalogphase im Prozessbaum | 364,4 MiB | 328,9 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 239,1 MiB | 238,6 MiB |
| Gesamtspitze | 364,4 MiB | 380,9 MiB |
| Laufzeit ab Shell-Aufruf | 1.494,8 s | 1.484,2 s |

Der Modellprozess meldete nach 1.200 Flusszielen maximal 124,4 statt
353,3 MiB. Während der Donau-Berechnung belegte er bei der gemeinsamen
Spitze allerdings 77,9 statt 61,6 MiB. Der Flussprozess belegte dabei
264,6 statt 261,0 MiB. Im Katalog sank der maximale RSS bis zum Ende der
Polygonberechnung von 295,9 auf 213,4 MiB. Die Katalogspitze lag nun
beim Manifest.

Das Ziel von 350 MiB wurde verfehlt. Die Gesamtspitze lag nach 85,57 s
beim Regionalimport vor dem Einsatz der beiden neuen Puffer. Der Import
selbst belegte dabei 321,9 statt 320,8 MiB. Die übrigen Prozesse belegten
zusammen 59,0 statt 29,6 MiB. Die Schwankung der wartenden Prozesse muss
bei der Planung der Speicherreserve berücksichtigt werden.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Gegenüber
leanbothfull4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die Daten der 39.434 erzeugten Flüsse, Strukturprüfung und Flussstatus
blieben gleich. Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null.

## Kurze OSM-Tags und isolierte Bibliotheksprüfung (parentbuffull4)

Die regionale Tag-Tabelle übernimmt die sortierten Schlüssel und Werte
des PBF-Readers direkt. Kurze Zeichenketten bleiben im Eintrag. Längere
Werte bleiben vollständig erhalten. Die interne JSON-Verarbeitung nutzt
denselben Zeichentyp. Schnittstellen, die eigene String-Maps brauchen,
wandeln die Einträge erst bei der Übergabe um. Die Budgetschätzung zählt
die Textlängen zusätzlich zur bisherigen Pauschale pro Paar. Damit zählt
sie freie Zeichenplätze im Eintrag nicht noch einmal als Heap-Puffer.

Die native CLI prüft die konfigurierten GEOS- und PROJ-Bibliotheken
einschließlich Versionen vor dem Build in einem kurzlebigen Prozess.
Er endet vor dem Regionalimport. Der wartende Hauptprozess muss diese
Bibliotheken für die Prüfung nicht mehr selbst laden.

Im isolierten Vergleich mit denselben vorgefilterten PBF-Eingaben sank
der belegte Heap nach dem Import von 223,3 auf 178,3 MiB. Nach der
Gruppierung waren es 202,3 statt 247,3 MiB. Der Importprozess meldete
maximal 272,0 statt 290,8 MiB RSS. Die Prüfsummen beider Snapshots
stimmten jeweils mit der zugehörigen Datei überein. Koordinaten und
Gruppen waren bytegleich, die Metadaten nach Sortierung der JSON-Schlüssel
identisch. Die Reihenfolge der Map-Einträge kann sich unterscheiden.

Der Vollbuild für Bayern und Österreich verwendete wieder vier Worker
und vier Ziele je Gruppe. 6.556 Stichproben summieren den RSS des
Prozessbaums mit 200 ms Pause zwischen den Abfragen. Kurze Spitzen
können fehlen.

| Messwert | pagedbothfull4 | parentbuffull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 380,9 MiB | 329,4 MiB |
| Regionalindex und Archiv im Prozessbaum | 379,8 MiB | 380,1 MiB |
| Aktive Flussgruppen im Prozessbaum | 366,5 MiB | 341,2 MiB |
| Katalogphase im Prozessbaum | 328,9 MiB | 328,7 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 238,6 MiB | 236,8 MiB |
| Gesamtspitze | 380,9 MiB | 380,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.484,2 s | 1.518,7 s |

Bei der höchsten Importstichprobe belegte der Importprozess 275,8
statt 321,9 MiB und der Rust-Hauptprozess 20,7 statt 25,9 MiB.
Die Differenz beim Hauptprozess kann auch durch Schwankungen der
residenten Seiten beeinflusst sein. Die Gesamtspitze lag nach 181,28 s
beim Schreiben des Regionalarchivs um das 23.000. Ziel. Davon entfielen
332,4 MiB auf den Regionalprozess und 47,7 MiB auf die übrigen Prozesse.
Das Ziel von 350 MiB wurde damit um 30,1 MiB überschritten.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Gegenüber
pagedbothfull4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die Daten aller 39.434 erzeugten Flüsse, Flussstatus und Strukturprüfung
stimmten überein. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null.

159 Integrationstests bestanden. Im Rust-Testlauf bestanden 260 Tests
und sechs wurden ignoriert. Wie zuvor schlugen
`square_uses_reference_runtime_power_rounding` und
`containment_follows_links_before_parent_components` fehl.

## Temporäre ID-Mengen beim Schreiben des Regionalarchivs (archpeakfull4)

Im isolierten Referenzlauf wuchs der belegte Heap zwischen dem Start
der Archivierung und dem 2.000. Ziel um 1,6 MiB. Gleichzeitig stieg
der residente Speicher in der Kategorie `Malloc Large (empty)` laut
`vmmap` von 25,3 auf 111,2 MiB. Darin liegen große, bereits freigegebene
Blöcke. Das Verzeichnis der Flussziele war zu diesem Zeitpunkt erst
rund 0,4 MiB groß.

Die ID-Mengen verwenden ab 512 KiB für ihre Schlüssel eine anonyme
Speicherabbildung. Beim Vergrößern oder Freigeben endet auch die alte
Abbildung. Für kleine Tabellen und bei fehlgeschlagener Abbildung bleibt
der bisherige Vektor erhalten. Alle Nutzer von `IdSet` verwenden dieselbe
Implementierung. Die Belegung der Plätze und die Iterationsreihenfolge
bleiben unverändert.

Der Regionalprozess sortiert die Knoten-Weg-Paare vor dem Aufbau der
räumlichen Indizes und der Zuordnungen zu Flusszielen. Nach dem Aufbau
gibt er die ursprüngliche Reihenfolge der Regionaldaten frei. Jede
Flussauswahl liefert ihre eigene Reihenfolge für Archiv und Signatur.

Mit denselben vorgefilterten Eingaben sank das RSS-Maximum des isolierten
Regionalprozesses von 324,2 auf 305,1 MiB. Bei 23.000 Zielen sank der
aktuelle RSS von 292,5 auf 221,3 MiB. Für den anschließenden Vollbuild
wurde zusätzlich der Puffer für Knoten-Weg-Verknüpfungen von 8 auf 4 MiB
verkleinert. Wenn der Index der fehlenden Knoten vorliegt, reserviert
die Auswahl den Platz für die Knotenliste in einem Schritt.

Der Vollbuild für Bayern und Österreich verwendete vier Worker und vier
Ziele je Gruppe. Die 6.621 Stichproben summieren den RSS des Prozessbaums
mit 200 ms Pause zwischen den Abfragen. Kurze Spitzen können fehlen.

| Messwert | parentbuffull4 | archpeakfull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 329,4 MiB | 330,8 MiB |
| Regionalindex und Archiv im Prozessbaum | 380,1 MiB | 325,7 MiB |
| Aktive Flussgruppen im Prozessbaum | 341,2 MiB | 356,8 MiB |
| Katalogphase im Prozessbaum | 328,7 MiB | 286,2 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 236,8 MiB | 235,9 MiB |
| Gesamtspitze | 380,1 MiB | 356,8 MiB |
| Laufzeit ab Shell-Aufruf | 1.518,7 s | 1.533,8 s |

Beim 23.000. Ziel belegte der Archivprozess noch 239,2 MiB. Er meldete
bis zum Ende der Archivierung maximal 296,2 MiB. Die höchste gemeinsame
Stichprobe lag nach 296,65 s in der Donaugruppe 259. Der Flussprozess
belegte 258,1 MiB, der Modellprozess 78,9 MiB und die übrigen Prozesse
19,8 MiB. Gegenüber dem vorherigen Lauf blieb der Flussprozess bei der
Spitze nahezu gleich. Das Ziel von 350 MiB wurde um 6,8 MiB überschritten.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Gegenüber
parentbuffull4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die Daten aller 39.434 erzeugten Flüsse, Flussstatus und Strukturprüfung
stimmten überein. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null. Nach dem Vergleich wurde die temporäre Ausgabe entfernt.
Bericht und beide HTML-Seiten liegen in `var/measurements/archpeak/result`.

159 Integrationstests und 261 Rust-Tests bestanden. Sechs Rust-Tests
wurden ignoriert. Wie zuvor schlugen die Tests
`square_uses_reference_runtime_power_rounding` und
`containment_follows_links_before_parent_components` fehl.

## Große Knotenlisten im wartenden Modellprozess (donauidsfull4)

Das private Regionalarchiv schreibt ab 65.536 Knoten die IDs einer
Auswahl in der ursprünglichen Reihenfolge als ausgerichtete 64-Bit-Werte
direkt vor den JSON-Eintrag. Der Eintrag enthält dann eine leere
Knotenliste. Das Verzeichnis nennt die Länge des binären Abschnitts.
Kleine Auswahlen bleiben vollständig im JSON. Die Verweise auf Wege,
Relationen und Flussverknüpfungen behalten ihre bisherige Bedeutung.

Der Modellprozess bildet für den isolierten Flussprozess nur den
benötigten Abschnitt der unveränderlichen Datei ab. Er liest Koordinaten,
Tags und Tag-Reihenfolgen mit denselben IDs und gibt die Abbildung
nach dem Schreiben der jeweiligen Eingabedatei frei. Der direkte Pfad
ohne isolierten Flussprozess kann die IDs weiterhin in einen eigenen
Vektor übernehmen. Das öffentliche Worker-Format bleibt unverändert.

Der isolierte Vergleich der vier Flüsse aus Gruppe 259 ergab bei der
gemeinsamen Spitze 16,1 statt 25,8 MiB für den Modellprozess und 268,6
statt 279,8 MiB für Modell- und Flussprozess zusammen. Während des
Referenzlaufs wurde parallel kompiliert. Alle zwölf Ausgabedateien waren
bytegleich. 23 gezielte Rust-Tests und 159 Integrationstests bestanden.

Der Vollbuild für Bayern und Österreich verwendete wieder vier Worker
und vier Ziele je Gruppe. Die 6.656 Stichproben summieren den RSS des
Prozessbaums mit 200 ms Pause zwischen den Abfragen. Kurze Spitzen
können fehlen.

| Messwert | archpeakfull4 | donauidsfull4 |
| --- | ---: | ---: |
| Regionalimport im Prozessbaum | 330,8 MiB | 333,0 MiB |
| Regionalindex und Archiv im Prozessbaum | 325,7 MiB | 308,6 MiB |
| Aktive Flussgruppen im Prozessbaum | 356,8 MiB | 329,4 MiB |
| Katalogphase im Prozessbaum | 286,2 MiB | 268,0 MiB |
| Nach Katalogende einschließlich Bericht im Prozessbaum | 235,9 MiB | 233,2 MiB |
| Gesamtspitze | 356,8 MiB | 333,0 MiB |
| Laufzeit ab Shell-Aufruf | 1.533,8 s | 1.540,1 s |

In der Donaugruppe 259 belegte der wartende Modellprozess bei der
gemeinsamen Spitze 59,3 statt 78,9 MiB und der Flussprozess 257,5
statt 258,1 MiB. Auch die übrigen Prozesse schwankten von 19,8 auf
12,6 MiB. Die Differenz lässt sich daher nur zum Teil der geänderten
Übergabe zuschreiben. Der höchste gemeinsame Messwert trat nach 83,61 s
beim Regionalimport auf. Das Ziel von 350 MiB wurde in diesem Lauf um
17,0 MiB unterschritten. Eine feste Obergrenze ist damit nicht belegt.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Gegenüber
archpeakfull4 änderten sich nur die Zeitstempel in Impressum und Statistik.
Die Daten aller 39.434 erzeugten Flüsse, Flussstatus und Strukturprüfung
stimmten überein. Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten.
CLI-Statistik und Bericht stimmen überein. Alle Zähler in `retained_after`
sind null. Nach dem Vergleich wurde die temporäre Ausgabe entfernt.
Bericht und beide HTML-Seiten liegen in `var/measurements/donauids/result`.

## Wiederholung des Vollbuilds unter 350 MiB (confirm350full4)

Vor der Wiederholung wurden 144 temporäre Dateien aus früheren Messungen
entfernt, darunter private Regionalarchive und zwei vorgefilterte PBF-Kopien.
Damit wurden 93,1 GiB frei. Die Liste steht in
`var/measurements/confirm350/removed.json`. Die ursprünglichen PBF-Dateien,
Messreihen, Berichte und separaten Vergleichsbuilds blieben erhalten.

Beide Läufe verwendeten dasselbe Rust-Programm (identische SHA-256),
Bayern und Österreich, vier Worker und vier Flussziele je Gruppe. Die
Wiederholung erfasste 6.430 Stichproben mit 200 ms Pause zwischen den
Abfragen. Jeder Messwert ist die Summe der gleichzeitig erfassten
RSS-Werte im Prozessbaum.

| Messwert | donauidsfull4 | confirm350full4 |
| --- | ---: | ---: |
| Regionalimport | 333,0 MiB | 316,1 MiB |
| Regionalindex und Archiv | 308,6 MiB | 291,6 MiB |
| Aktive Flussgruppen | 329,4 MiB | 329,1 MiB |
| Katalogphase | 268,0 MiB | 306,5 MiB |
| Nach Katalogende einschließlich Bericht | 233,2 MiB | 234,5 MiB |
| Gesamtspitze | 333,0 MiB | 329,1 MiB |
| Laufzeit ab Shell-Aufruf | 1.540,1 s | 1.489,9 s |

Bei der Wiederholung lag die höchste Stichprobe nach 289,67 s in der
Donaugruppe 259. Der Modellprozess belegte 59,3 MiB, der Flussprozess
259,2 MiB. Beide Vollbuilds blieben in den Stichproben mindestens
17,0 MiB unter 350 MiB. Kurze Spitzen zwischen den Abfragen und andere
Eingaben oder Einstellungen sind durch diese Messung nicht abgedeckt.

Alle 337.660 Dateien bestanden die Größen- und SHA-256-Prüfung. Nur
die Zeitstempel in Impressum und Statistik änderten sich. Strukturprüfung,
Flussstatus und die Daten der 39.434 erzeugten Flüsse stimmten überein.
Bei Q1644 und Q20826111 fehlen weiterhin Hauptflusskanten. Die CLI-Statistik
stimmte mit dem Bericht überein. Alle Zähler in `retained_after` waren null.
Bericht und beide HTML-Seiten liegen in `var/measurements/confirm350/result`.
Die übrige temporäre Ausgabe der Wiederholung wurde entfernt.
