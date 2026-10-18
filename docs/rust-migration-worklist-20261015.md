# Verbleibende Portierung: fortlaufende Arbeitsliste

Auftrag vom 15. Oktober: die verbleibenden Komponenten nacheinander umsetzen.
Die folgenden Punkte werden ohne erneute Freigabefragen abgearbeitet; produktive
Standardumschaltung und externe Datenänderungen sind davon getrennt.

- [x] Übrige SVG-Labels, Container und Interaktionen.
- [x] SVG-Links, Debugkarten und vollständiger Dokumentschreiber.
- [x] Persistenter nativer Worker mit geordneten Anfragen, Timeout/Abbruch und sicheren Fehlergrenzen.
- [ ] Datensatz-/Modellzustand und native Pipeline ohne vollständige JSON-Rückübertragung.
- [ ] Regional-Orchestrierung einschließlich Ressourcenlimits, Cache, Fortsetzung und Artefaktveröffentlichung.
- [ ] Verbleibende Metadaten-, Diagnose-, QA- und Katalog-Orchestrierung.
- [ ] Einzugsgebietsberechnung und Batch-Kommandozeilen.
- [ ] Verbleibende Wikidata-/Import-/Relations-Kommandozeilen und Netzwerkadapter.
- [ ] Eigenständiger Installations-/Runtimepfad und CLI-Kompatibilität.
- [ ] Abnahme mit verfügbaren echten PBFs, Gesamtzeit/Spitzen-RAM und visuellen Regressionen.

Die SVG-Stufe ist in river-svg-document-migration.md beschrieben. Die unveränderten
Python-Referenzpfade bleiben während der Migration verfügbar. Ein fehlender großer
PBF ist eine offene Abnahmevoraussetzung, kein Beleg für Parität oder Geschwindigkeit.

Der Worker-Schritt ist in persistent-worker-migration.md nachgewiesen. Native
PBF- und Graph-Handles bestehen bereits; die vollständige Modellkomposition
ohne Python-Paketierung bleibt der nächste offene Schritt.

Die native Hauptpfadauswahl kann nun direkt den gehaltenen Graphzustand nutzen;
Details und Prüfstand: retained-main-path-migration.md. Vollständige native
Modellkomposition und Integration in den normalen Modelltreiber bleiben offen.

Ein erster nativer Modellabschnitt aus dem PBF-Handle ist implementiert:
Graph/Pfad, Terminalbeweis und stehende Gewässer, Stammkilometer sowie
Punktereignisse. Prüfstand und verbleibende Phasen:
native-model-start-migration.md.

Auch Passagen, Polygongeometrie, Projektionen/Kreuzungen und Dammgrenzen
werden nun aus gehaltenem Modellzustand nativ komponiert; siehe
native-model-features-migration.md. Datensatzrevisionen schützen Fortsetzungen
vor inzwischen ersetzten PBF-Handles. Seitenlauf-/Transfer- und endgültige
Quell-/Mündungs-/Modellkomposition bleiben offen.

Gerichtete Empfänger, bewiesene Elternzuweisung und ein vorläufiger
Quellfortsetzungskandidat werden ebenfalls im gehaltenen nativen Modell
komponiert; siehe native-model-connections-migration.md. Endgültige Quelle
bleibt bis zur Zweig-/Umleitungs-/Quellbildungsentscheidung offen.

Gerichtete Transfers einschließlich Graph-/Komponentenansichten und
Integer-Set-Reihenfolgen werden ebenfalls im gehaltenen Modell komponiert;
siehe native-model-transfers-migration.md. Seitenlaufmontage und abschließende
Quell-/Spender-/Modellentscheidungen bleiben der nächste Abschnitt.

Die vollständige bisherige `find_side_networks`-Stufe ist nun ebenfalls im
gehaltenen Modell komponiert: gerichteter Graph, bewiesene Kanalorientierung,
Pfadsuche, Gruppen, Metadaten und Routen-/Zweigmontage. Details:
native-model-side-networks-migration.md. Nächste Grenze ist die Zusammenführung
mit Transfers, direkten Hauptlaufzweigen und der Untergrund-/Merkmalsmontage;
danach folgen Quellbildung, Spenderentscheidungen und Modellfinalisierung.

Auch die Zusammenführung von Seitennetzen und Transfers, direkte
Hauptlaufzweige sowie Untergrund- und Seitenmerkmalsmontage laufen nun aus dem
gehaltenen Zustand; siehe native-model-branches-migration.md. Nächste Grenze
sind Quellbildung, Spenderentscheidungen und Modellfinalisierung, anschließend
Regional-/CLI-Komposition. Python bleibt weiterhin Standard.

Quellbildung, Spenderauswahl, Quellbeschreibung, Sortierung und vollständige
neutrale Modellmontage laufen nun ebenfalls aus gehaltenem Zustand;
siehe native-model-finalization-migration.md. Offen bleiben der öffentliche
native Gesamteinstieg, die Integration in Modell-/Regional-/CLI-Treiber und
die große reale PBF-/Zeit-/RSS-Abnahme. Python bleibt Standard.

Ein öffentlicher gehaltener Modelleinstieg ist über `--model-backend native`
in Einzel-CLI und Regional-Build verfügbar; dazu gehören Python-Dataset- und
direkte PBF-APIs. Siehe native-model-entry-migration.md. Offen bleiben die
weitere Verringerung von Transport/Kopien, native regionale Koordination und
die große reale PBF-/Zeit-/RSS-Abnahme. Python bleibt Standard.

Der vollständige Build-Benchmark unterstützt nun auch den gehaltenen nativen
Modus und prüft Worker-/Laufzeit-Fingerabdrücke. Siehe
native-build-benchmark.md. Die reale PBF-Abnahme bleibt offen; der vorhandene
RAM-Wert erfasst nur den Regional-Hauptprozess.


Der echte Niedersachsen-Auszug vom 15.10.2026 wurde für Elbe, Oker und
Mühlengraben geprüft. Eine native Polygon-Paketregression verursachte einen
Elbe-Timeout und ist behoben; alle zwölf verglichenen Ergebnisdateien sind
anschließend bytegleich. Native ist im gemessenen Einzellauf weiterhin
langsamer und speicherhungriger. Details: native-polygon-scope.md.
Die umfassende Leistungs-/RAM-Abnahme bleibt offen; Python bleibt Standard.


Die Polygonkomposition verwendet Pfadpositionen, Koordinaten, räumliche
Kandidatenindizes und GEOS-Kontext pro Pfad wieder. Direkte Elbe-Vergleiche
sinken von 32,6–34,7 auf 14,5–16,0 s bei gleichen Modellen; der ausgewählte
Niedersachsen-Build liefert erneut zwölf bytegleiche Ergebnisdateien. Die
Gesamtzeit sinkt im Einzellauf von 195,1 auf 145,1 s, bei auch kürzerem
PBF-Laden und unverändert rund 5,29 GiB abgetasteter Prozessbaum-RSS.
590 gezielte Release-Tests und 35 Rust-Tests bestehen. Details:
native-polygon-route-index.md. Große interne JSON-Pakete/Kopien und die
umfassende Leistungs-/RAM-Abnahme bleiben offen; Python bleibt Standard.


Interne Geometriepakete für Flächen, Bauwerke und Brücken sind nun auf
Kandidaten, Pfad und benötigte Mitglieder/Wasserflächengrenzen begrenzt. Alle
zwölf Ergebnisdateien der Niedersachsen-Auswahl bleiben bytegleich. Im
abwechselnden direkten Elbe-Vergleich sinkt die Modellzeit von 15,5–16,2 auf
13,5–14,0 s; die Oker-Zweigstufe sinkt im regionalen Einzellauf von 8,0 auf
4,1 s. Der Gesamtlauf ist wegen auch langsamerer anderer Phasen diesmal
länger (183,9 statt 145,1 s), ohne nachgewiesenen RAM-Vorteil. 590 gezielte
Release-Tests, 35 Rust-Tests, rustfmt und Clippy bestehen. Details:
native-geometry-packets.md. Lokale Prüfungen sind maßgeblich; GitHub-CI wird
auf Nutzerwunsch nicht als Abschlussbedingung verwendet. Python bleibt Standard.


Die sechs gehaltenen Modellstufen lesen ihren Zustand per Referenz und liefern
nur neue Felder. Beim normalen Überschreiben desselben Handles entfallen die
vollständigen Zustandskopien und die erneute Größenmessung unveränderter Felder.
Feldübernahme und Speicherabrechnung bleiben bei Rechen-/Limitfehlern atomar;
separate Präfixhandles bleiben unverändert. 769 erweiterte Release-Tests und
38 Rust-Tests einschließlich drei neuer Abrechnungs-/Atomaritätstests bestehen.
Die reale Niedersachsen-Auswahl liefert erneut zwölf bytegleiche Dateien.
123,09 s und 5,28 GiB sind ein neuer Einzelwert nach Umgebungsreset, keine
kontrollierte Leistungs-/RAM-Abnahme. Details: native-model-updates.md.
Python bleibt Standard; lokale Prüfungen sind maßgeblich.


Der Python-Dataset-Import liest typisierte Daten nun direkt aus dem geliehenen
Anfragepuffer; der allgemeine JSON-Zwischenbaum entfällt. Anfrage-JSON wird
kompakt übertragen. Beim abwechselnden realen Elbe-Importvergleich sinkt die
Importzeit von 1,77–1,94 auf 1,40–1,49 s und die Anfragegröße um rund 11 %.
Beide vollständigen Modelle stimmen mit Python überein; ein allgemeiner
Modellgewinn ist nicht nachgewiesen. Die kapazitätsabhängige Retained-Schätzung
steigt leicht. 771 Release-Tests, 40 Rust-Tests, rustfmt und Clippy bestehen.
Erneut zwölf bytegleiche regionale Dateien; 121,00 s und 5,27 GiB sind
Einzelwerte ohne umfassende Leistungs-/RAM-Abnahme. Details:
native-direct-import.md. Python bleibt Standard; lokale Prüfungen sind maßgeblich.


Eine gehaltene Region besitzt nun wiederverwendbare native Auswahlindizes und
kann geordnete Teilmengen direkt als Worker-Datensätze bereitstellen. Die
Auswahl bewahrt Python-ID-/GEOS-Kandidatenreihenfolgen; Indexlebensdauer und
Speicherbudget sind an den Quelldatensatz gebunden. 834 erweiterte Release-Tests,
40 Rust-Tests, rustfmt und Clippy bestehen. Nach einmaligem nativem Import des
Niedersachsen-Auszuges stimmen für Elbe, Oker und Mühlengraben geordnete IDs,
vollständige Modelle und neun Pipeline-Dateien mit frischen Python-Referenzen
überein. Der bestehende Regional-Treiber wird noch nicht umgestellt; regionale
Gebietszuordnung, Katalog/Manifest, Cache und Jobkoordination bleiben der nächste
Integrationsschritt. Kein End-to-End-Leistungs-/RAM-Nachweis. Details:
native-regional-subsets.md. Python bleibt Standard; lokale Prüfungen sind maßgeblich.


Der serielle Regional-Build kann die native Region und Auswahlindizes nun mit
`--regional-backend native --model-backend native --jobs 1` wiederverwenden.
Neue Flussmodelle nutzen direkt gehaltene Teilmengen; Katalog, Fingerprints,
Gebietszuordnung und die übrige Publikation bleiben im bestehenden Ablauf.
Cache-Treffer überspringen native Teilmengen-/Modellbildung. Quelle und Indizes
werden nach den Flussjobs vor der großen globalen Nachbereitung freigegeben;
der vorherige Speicherschutzabbruch zählt nicht zur erfolgreichen Abnahme.
273 gezielte Release-Worker-Tests bestehen. Die korrigierte Niedersachsen-CLI
liefert für drei Diagramme und den 12.089-Gewässer-Katalog 475 bytegleiche
veröffentlichte Dateien gegenüber einem frischen Python-Build. Im Einzellauf
benötigt Native 136,14 s und 6,56 GiB abgetastete Prozessbaum-RSS, Python
94,85 s und 4,20 GiB. Kein Leistungs-/RAM-Vorteil; die Python-Region bleibt
zusätzlich erforderlich. Offen: parallele Koordination, weitere native
Katalog-/Cache-/QA-/Exportgrenzen und eine wiederholte breite Abnahme.
Details: native-regional-driver.md. Python bleibt Standard; lokale Prüfungen
sind maßgeblich.


Der native Regional-CLI-Modus hält seine vollständige Python-Region nur noch
für die anfängliche Katalog-/QA-/Identitätsvorbereitung. Vor den Flussjobs
werden die eigenen OSM-Dictionaries geleert; geordnete Adapterrecords kommen
in Paketen aus dem gehaltenen nativen Datensatz. Abweichende Tag-Schlüsselfolgen
bleiben ohne vollständige OSM-Objekte für bytegleiche Metadaten erhalten.
Eine konservative Publikationssicht erhält Wasserflächen-Kandidaten,
Mitglied-Way-Unterdrückung und Hauptpfadkoordinaten. API-Aufruferdaten bleiben
unverändert; `dataset=None` mit nativen PBF-Eingaben wählt den besessenen Pfad.
381 gezielte Release-Tests, 40 Rust-Tests, rustfmt und Clippy bestehen.
Der echte Niedersachsen-Build liefert für drei Diagramme, 12.089
Kataloggewässer und die Nachbereitung erneut 475 bytegleiche Dateien sowie
gleiche fachliche QA-/Buildfelder. Die Publikationssicht enthält 291.325
statt 2.967.300 Nodes. Der neue native Einzellauf benötigt 125,12 s und
4,68 GiB Prozessbaum-RSS, der frische Python-Lauf 92,49 s und 4,06 GiB.
Zuvor wurden für Native 136,14 s und 6,56 GiB gemessen; das ist kein
wiederholter kontrollierter Versionsvergleich. Offen bleiben die anfängliche
Python-Katalog-/QA-Vorbereitung, parallele Koordination und breitere wiederholte
Abnahmen. Details: native-compact-region.md. Python bleibt Standard.

## Optional wiederverwendete Flussworker

`--native-worker-reuse` bietet einen privaten Rust-Worker pro Poolprozess über
mehrere erfolgreiche Jobs mit vollständiger Zustandsfreigabe und Neustart
nach Fehlern. Der Schalter bleibt wegen fehlenden allgemeinen Leistungs-/
Speichervorteils standardmäßig aus; siehe [Worker-Wiederverwendung](native-worker-reuse.md).
Regionale Jobkoordination, Cache-/Fortsetzungssteuerung und globale
Publikationsmontage bleiben teilweise Python. Die vollständige Ablösung wird
weiter grob auf 85 Prozent nach Funktionsumfang geschätzt (±10 Prozentpunkte,
keine Zeitprognose). CLI-/Netzwerk-/Einzugsgebietsarbeiten, Installation und
breite reale Abnahmen bleiben offen.

## Serieller nativer Regionalmodell-Batch

Schema 85 übernimmt eine geordnete Flussliste und führt native Auswahl und die
vollständige Modellkette ohne Python-Aufruf zwischen den Modellstufen aus.
Ergebnisse bleiben budgetiert abrufbar; Flussfehler werden samt Phase gesammelt,
temporärer Zustand wird vor dem nächsten Fluss freigegeben. Ein eigener CLI
exportiert neutrale Modelle und Fehlerberichte aus PBF-Eingaben. Details:
[native-regional-model-batch.md](native-regional-model-batch.md).
Die Website-Integration ist inzwischen experimentell zuschaltbar; siehe den
folgenden Abschnitt. Ein begrenzter Rust-Threadpool bleibt offen. Die grobe
Gesamtschätzung bleibt unverändert.


## Modell-Batches im regionalen Website-Build

`--native-model-batch-size N --jobs 1` kann die native Modellsteuerung im
Website-Build experimentell zuschalten. Nur offene Flüsse gelangen nach
Fingerprint-/Cache-/Zurückstellungsprüfung in den Rust-Aufruf. Die bestehenden
Adapter veröffentlichen fertige Modelle; Ergebnisse und temporärer Zustand
werden auch an Fehlergrenzen freigegeben. Cacheumschaltung und Ausgabeparität
sind geprüft. Details: [Website-Integration](native-regional-model-batch-site.md).
Der Standard bleibt aus. Begrenzte native Parallelität ist inzwischen optional
verfügbar. Weitere Cache-/Fortsetzungs-/Publikationssteuerung bleibt offen; die grobe
Gesamtschätzung wird durch diese Teilintegration nicht neu beziffert.


## Begrenzte native Modellparallelität

`--native-model-workers N` verteilt einen aktivierten Modell-Batch in begrenzten
Wellen auf eigene Rust-Modellthreads. Auswahlindex und Quelle bleiben im
Anfragethread, C-Kontexte und Modellzustände gehören dem jeweiligen Modellthread.
Feste Anteile am freien Haltebudget und geordnete Ergebnisübernahme vermeiden
vom Threadtiming abhängige Budgetfehler. Der Standard bleibt seriell. Details:
[native-model-parallel.md](native-model-parallel.md). Adaptive Verteilung,
Wiederverwendung über Batchgrenzen und breite Skalierungs-/Ressourcenabnahmen bleiben offen.


## Gewichtete Budgetanteile der Modellwellen

Das verfügbare Schema-86-Haltebudget wird jetzt vor Jobstart anhand der
Datensatzgrößen verteilt. Datensätze werden in Eingabereihenfolge reserviert;
zu große Datensätze blockieren kleinere spätere Jobs nicht. Das übrige Budget
wird proportional verteilt, Rundungsbytes bleiben geordnet. Modellbedarf kann
vom Datensatzgewicht abweichen; es gibt weiterhin keinen Retry und keine
allgemeine Passgarantie. Serielle Standards und Besitzverträge bleiben erhalten.
Details und Validierung: [native-model-parallel.md](native-model-parallel.md).


## Modellthreads innerhalb eines Batches wiederverwenden

Jeder zugelassene Schema-86-Platz startet seinen Thread erst bei Bedarf und
nutzt ihn in späteren Wellen erneut. Begrenzte Kanäle, vollständige
Wellenbarrieren und frische Stores/C-Kontexte pro Fluss erhalten Budget- und
Besitzgrenzen. Vor der Batchantwort enden sämtliche Threads. Der interne
Anfragepuffer wird auch bei Unwind freigegeben. Adaptive Verteilung und
Wiederverwendung über Batchgrenzen bleiben offen.
Details: [native-model-thread-reuse.md](native-model-thread-reuse.md).


## Kompakte Rückübertragung für die Batch-Publikation

Der native Website-Batch kann Modell und Publikationsfakten per Schema 87 aus
dem gehaltenen Ergebnis lesen. Ein vollständiger Graph und sein Python-
Richtungsgraph müssen dafür nicht mehr zurückübertragen und rekonstruiert werden.
Hauptlaufmengen und deren Konstruktionsreihenfolge bleiben für Metadaten und QA
erhalten. Das Modell selbst und die OSM-Ausgabeadapter bleiben noch in Python;
der vollständige Graph bleibt bis zum Drop im Worker. Vollständig native
Publikation und weitere Verringerung der Transfers bleiben offen.
Details: [native-model-publication-view.md](native-model-publication-view.md).


## Modell-QA direkt aus dem gehaltenen Batch-Ergebnis

Schema 88 verwendet Modell und Hauptlauftopologie im Worker und übernimmt nur
noch die genaue OSM-Publikationsauswahl aus Python. Regeln, Befunddecoder und
Python-Vergleich bleiben gemeinsam genutzt; Besitzer und Budget des Ergebnisses
ändern sich nicht. OSM-Adapterdaten und das Modell für die Ausgabe werden weiter
übertragen. Vollständig native Publikation bleibt offen.
Details: [native-retained-model-qa.md](native-retained-model-qa.md).


## OSM-Metadaten aus dem gehaltenen Batch-Modell

Schema 89 bestimmt öffentliche Objektrollen aus dem im Worker gehaltenen Modell
und dessen Hauptlauf-Way-IDs. Python liefert die genaue Objektverfügbarkeit und
Relationseigenschaften und ergänzt weiterhin die unveränderten Tags. Regeln,
Decoder und Vergleich werden gemeinsam genutzt; Besitz/Budget bleiben erhalten.
Vollständig native Publikation und die übrigen OSM-Adapter bleiben offen.
Details: [native-retained-model-metadata.md](native-retained-model-metadata.md).


## Metadaten-Verfügbarkeit lokal abgleichen

Schema 90 liefert einen validierten Objekt-/Rollenplan aus dem gehaltenen Modell.
Python gleicht ihn mit den vorhandenen Publikationsobjekten ab und ergänzt deren
Tags. Vollständige OSM-ID-Listen entfallen aus dieser Anfrage; Relationseigenschaften
und die übrigen Publikationsadapter bleiben erhalten. Schema 89 bleibt direkt
verfügbar. Vollständig native Publikation bleibt offen.
Details: [native-metadata-role-plan.md](native-metadata-role-plan.md).


## GeoJSON direkt aus gehaltenen Modellen

Schema 91 verwendet die GeoJSON-relevanten Felder des gehaltenen Batch-Modells
und übernimmt nur die genaue OSM-Geometrieauswahl und den temporären Ausgabepfad
aus Python. Bestehende Feature-Erzeugung, Byteformat, Koordinatenprüfung und
atomare Veröffentlichung bleiben erhalten. OSM-Geometriedaten und die übrigen
Ausgabeadapter werden weiter übertragen bzw. verwendet.
Details: [native-retained-model-geojson.md](native-retained-model-geojson.md).


## GeoJSON-Datei lokal prüfen statt erneut übertragen

Schema 92 bestätigt die temporär geschriebene GeoJSON-Datei mit Identität, Pfad
und Länge. Python liest sie begrenzt ein und verwendet die bestehenden
Geometrie-/Vergleichsprüfungen vor atomarer Veröffentlichung. Die vollständige
GeoJSON-Antwort entfällt beim gehaltenen Dateiexport; Schema 91 bleibt für
In-Memory-Ergebnisse erhalten. OSM-Geometrieanfragen und übrige Adapter bleiben.
Details: [native-geojson-file-ack.md](native-geojson-file-ack.md).


## GeoJSON-Geometrieauswahl aus dem gehaltenen Modell

Schema 93 liefert die benötigten Objektkennungen für den gehaltenen GeoJSON-
Export. Python schließt Relations-Ways und Knoten ein und überträgt alle
Relationsidentitäten, aber keine unbenutzten Knoten-/Way-Geometrien.
In-Memory- und Dateiexport behalten ihre bestehenden Ausgabeprüfungen.
Details: [native-geojson-geometry-subset.md](native-geojson-geometry-subset.md).


## Renderplan beim vollständigen SVG nur einmal berechnen

Schema 94 erzeugt Plan und vollständiges SVG gemeinsam. Der produktive Rust-/
Compare-Pfad validiert weiterhin beide Ergebnisse; die zweite Modellpaketierung,
Übertragung und native Planberechnung entfallen. Eigenständige Pläne und direkte
Schema-1-Dokumentaufrufe bleiben verfügbar.
Details: [native-svg-single-plan.md](native-svg-single-plan.md).


## Native SVG-Datei lokal validieren und atomar veröffentlichen

Schema 95 liefert den einmalig berechneten Plan und eine Bestätigung der von
Rust temporär geschriebenen SVG-Datei. Python liest begrenzt ein, validiert wie
bisher und ersetzt das Ziel erst nach erfolgreichem Vergleich atomar. Die
vollständige SVG-Antwort über die Pipe entfällt. Der Plan und die Eingabedaten
werden weiterhin übertragen.
Details: [native-svg-file-ack.md](native-svg-file-ack.md).


## SVG direkt aus dem gehaltenen Batch-Modell

Schema 96 verwendet das fertige native Modell für den bestehenden SVG-Planer und
Dokumentschreiber. Python liefert Optionen, Abfragekilometer und Identitätstoken,
aber kein vollständiges Modell mehr für diesen Export. Plan-/Dokumentvergleich,
begrenztes Dateilesen und atomare Veröffentlichung bleiben erhalten.
Details: [native-retained-model-svg.md](native-retained-model-svg.md).


## Gehaltenes Modell auch für zusätzliche Standalone-SVGs

Der native Regionalbatch gibt denselben Modellschlüssel an die primäre und die
optionale Standalone-SVG weiter. Beide verwenden Schema 96 innerhalb der
bestehenden Besitzer-Lebensdauer. Cache-, Fehler- und Freigabeverhalten bleiben
geprüft; ein neues Rust-Protokoll ist nicht erforderlich.
Details: [native-retained-standalone-svg.md](native-retained-standalone-svg.md).

Schema 97 exportiert nun auch `river.json` direkt aus dem gehaltenen fertigen
Batch-Modell. Nur die aktuellen Publikationsmetadaten werden dafür noch von
Python serialisiert; die vollständigen Modellfelder entfallen in dieser Anfrage.
Geordneter Metadaten-Text, Dataclass-Feldreihenfolge und -Standardwerte sowie
Q-/R-/W-Identitäten bleiben erhalten. Bestätigungs-/Dateiprüfung und atomare
Veröffentlichung stehen vor der Freigabe der Ausgabe. Details und reale Abnahme:
[native-retained-model-json.md](native-retained-model-json.md). Das vollständige
Modell wird weiterhin für andere Python-Adapter gelesen; vollständig native
Publikation und Graphfreigabe bleiben offen.

Die reale Schema-97-Abnahme umfasst 16 River-JSON-Schreibaufrufe: acht
anfängliche Exporte und acht unveränderte freie Schema-84-Neuschreibungen nach
Verwaltungsgebietszuordnung. Zusammen sinkt dieser Verkehr um 30,807 %, bei
608 bytegleichen öffentlichen Dateien. 853 verschiedene Python-Prüffälle und
64 Rust-Tests bestehen. Die Gebietszuordnung verändert auch Zweigfelder und
bleibt eine offene Grenze der vollständigen nativen Veröffentlichung.

Schema 98 ergänzt die anschließenden Gebietsmetadaten nun aus der vorhandenen
`river.json`, ohne das vollständige Python-Modell erneut zu Rust zu senden.
Nur die berechneten Gebietssätze werden übertragen. Modelle und Graphen sind
weiterhin vor dieser Stufe freigegeben. Details, Grenzen und Prüfstand:
[native-area-json-patch.md](native-area-json-patch.md). Das Lesen und Ergänzen
des Python-Dictionaries sowie die bisherigen Gebietsabfragen bleiben bestehen.

Die reale Schema-98-Abnahme bestätigt 608 bytegleiche öffentliche Dateien.
Der Verkehr der acht Gebiets-Neuschreibungen sinkt um 93,787 %,
über alle 16 River-JSON-Aufrufe um 69,829 %.
686 verschiedene Python-Prüffälle, 64 Rust-Tests,
Formatprüfung und Clippy bestehen. Python liest das Modell weiterhin für die
Gebietsabfragen; diese Orchestrierung bleibt die nächste offene Grenze.

Schema 99 liefert für die Gebietszuordnung nur Hauptpfad und Zweigkoordinaten
aus `river.json`. Schema 100 bindet das Update an den Eingabe-Hash; die
Ausgabekontrolle liest höchstens 64 KiB pro Block und prüft Länge/SHA-256.
Damit entfallen vollständige Python-Modell-Dictionaries in dieser nativen
Stufe einschließlich der bisherigen JSON-Ausgabevalidierung. Compare behält
die vollständige Referenz. Details: [native-area-file-view.md](native-area-file-view.md).
Weitere Publikationsadapter, Gebietsabfragen und Python-Orchestrierung bleiben.

Die reale Schema-99/100-Abnahme bestätigt 608 bytegleiche
öffentliche Dateien und 64 unveränderte Flussdateien
gegenüber Schema 98. Vollständige Python-Modell-Dekodierungen in der Gebietsstufe:
16 → 0. Der gemessene Datei-IPC steigt dabei um 28,333 %;
die zusätzliche Ansicht und ihre Daten sind in der Abnahme enthalten.
757 Python-Prüffälle und 64 Rust-Tests bestehen.
Weitere globale Adapter sowie Gebietsabfragen bleiben Python-Orchestrierung.

Schema 101/102 hält nun die zusammengesetzten GEOS-Gebietspolygone in einer
aufrufereigenen Worker-Session. Quelldaten werden einmal übertragen; folgende
Abfragen senden nur Modus und Koordinaten. Ein eigener Kontextthread wahrt
die GEOS-Lebensdauer ohne Casts. Budgetschätzung, Typkollisionen, explizites
Close und `finally`-Freigabe sind integriert. Details und reale Abnahme:
[native-retained-area-index.md](native-retained-area-index.md). Gebietsabfragen,
Koordinaten und die weitere Orchestrierung bleiben Python-Aufgaben.
Der Regional-CLI unterstützt außerdem `--areas-backend python|rust|compare`.
Ohne ausdrückliche Auswahl verwendet `--model-backend native` nun Rust-Gebiete;
andere Modellbackends behalten den bisherigen Python-Gebietsstandard. Die
aufgelöste Auswahl wird im Backend-/Cache-Fingerprint berücksichtigt.

Die reale Schema-101/102-Abnahme bestätigt 608 bytegleiche
öffentliche Dateien zwischen vorherigen Python-Gebieten und vollständig
gehaltenen Rust-Gebieten. Alle 758 Abfragedeskriptoren stimmen überein; der
Rust-Pfad sendet die Geometrie einmal und gibt Thread sowie Budget wieder frei.
Ein separat begrenzter nativer Vergleich (Index plus zwei echte Abfragen)
reduziert seine Geometriepakete von drei auf eins. Diese Teilmessung ist keine
IPC-Senkung gegenüber dem Python-Produktionspfad. 875
Python-Prüffälle und 64 Rust-Tests bestehen; weitere globale Orchestrierung bleibt.

Der native Regional-CLI kann Grenzdaten nun direkt im Worker aus PBF laden
(Schema 103). Das vollständige Python-Grenzdataset und sein Geometrie-IPC-Paket
entfallen; der bestehende Schema-102-Index bleibt für die Abfragen erhalten.
Python-/Compare-Optionen und Dataset-Aufrufer behalten ihre bisherigen Pfade.
915 verschiedene Python-Fälle und 64 Rust-Tests bestehen. Details:
[native-pbf-area-index.md](native-pbf-area-index.md). Die verbleibende globale
Orchestrierung, Koordinatenbildung und Gebiets-Dateianreicherung bleiben offen.

Die reale Schema-103-Abnahme bestätigt erneut 608 bytegleiche öffentliche
Dateien und 758 gleiche Gebietsdeskriptoren. Das Python-Geometriepaket entfällt;
der gemessene Gebietsverkehr beider Richtungen sinkt um 98,540 Prozent
(alle anderen Workertransfers ausgeschlossen). Index, Budget und Thread sind
nach Drop frei. Verbleibend sind insbesondere die einzelnen Python-gesteuerten
Gebietsabfragen und die weitere Dateianreicherung/Orchestrierung.
Die Gesamtmessung zeigt gleichzeitig höheren Prozessbaum-RSS (4,339 → 5,590 GiB)
und höhere CLI-Zeit (141,423 → 147,639 s); ein allgemeiner Performancevorteil ist
nicht belegt. Das Eingrenzen der höheren Speicherspitze ist der nächste
Untersuchungsschritt vor weiterer Bündelung der Gebietsabfragen.

Die Speicherüberlagerung ist jetzt lokalisiert und durch früh vorbereitete
Schema-103-Gebietsindizes reduziert: Im kontrollierten Paar sinkt der
Prozessbaum-Peak von 5,503 auf 3,779 GiB
(31,337 Prozent), bei praktisch gleicher CLI-Zeit und
608 bytegleichen öffentlichen Dateien. 921 Python-Prüffälle bestehen. Die
frühe Reservierung wird bei parallelen Modell-Lanes berücksichtigt; kleine
Cachebudgets können entsprechend früher scheitern. Details und vollständige
Phasen-/Prozessnachweise: [native-area-memory-scheduling.md](native-area-memory-scheduling.md).
Verbleibend ist insbesondere die Bündelung der einzelnen Gebietsabfragen
und ihrer Dateianreicherung sowie die weitere globale Orchestrierung.

Schema 104 bündelt nun Hauptpfad-/Zweigpunktabfragen in Pakete mit höchstens
1.024 Einträgen. Im vollständigen Acht-Fluss-Vergleich sinken Query-RPCs von
757 auf acht; alle 608 aktuellen öffentlichen Dateien bleiben bytegleich.
Die 757 geometrischen Prüfungen bleiben erhalten. Einschließlich Schema-99/100-
Dateiaufrufen, Indexerstellung und Drop sinkt der Gebietsverkehr um
11,995 Prozent; andere Workertransfers sind ausgeschlossen.
1.010 Python-Fälle und 64 Rust-Tests bestehen. Details:
[native-area-query-batches.md](native-area-query-batches.md). Offen bleibt die
Zusammenführung von Gebietszuordnung und Dateiaktualisierung sowie weitere
globale Orchestrierung. Der Impressum-Footer auf main bleibt erhalten.

Schema 105 führt die gehaltenen Gebietsabfragen und die Dateiaktualisierung
nun im Worker zusammen. Ergebnis-Metadaten und `areas_json` passieren Python
im unveränderten nativen Standardpfad nicht mehr. Hashbindung, blockweise
Dateiprüfung und atomare Veröffentlichung bleiben erhalten; öffentliche
Metadatenänderungen und gemischte Compare-Einstellungen behalten die dafür
notwendigen bisherigen Adapterprüfungen. 1.117 Python-Prüffälle und 64
Rust-Tests bestehen. Details und reale Abnahme:
[native-area-file-enrichment.md](native-area-file-enrichment.md).
Im finalen Acht-Fluss-Paar bleiben 608 öffentliche Dateien bytegleich;
Gebiets-RPCs sinken von 26 auf 18 und der Gebietsverkehr um 24,287 Prozent.
Offen bleiben die Schema-99-Dateiansicht, Hauptpfad-Koordinatenbildung in
Python sowie weitere globale Orchestrierung. Der Impressum-Footer bleibt erhalten.

Schema 106 löst Hauptpfadknoten nun direkt gegen die gehaltene native PBF-Region
auf und liest das Modell für die Gebietszuordnung im Worker. Im geeigneten
nativen Standardpfad entfallen Schema 99 und das Hauptpfad-Koordinatenpaket.
Die Quelle bleibt dafür bis zum Ende der Gebietsphase reserviert und wird
vor den weiteren globalen Adaptern freigegeben. Compare und veränderte
öffentliche Metadaten behalten ihre bisherigen Prüfpfade. 1.199 verschiedene
Python-Fälle und 64 Rust-Tests bestehen. Details und reale Abnahme:
[native-area-dataset-file.md](native-area-dataset-file.md). Im Acht-Fluss-Paar
bleiben 608 öffentliche Dateien bytegleich; Gebiets-RPCs sinken von 18 auf zehn
und der Gebietsverkehr um 66,891 Prozent. Der Prozessbaum-Peak bleibt im
Messpaar ähnlich (3,849 → 3,838 GiB); eine allgemeine Laufzeit-/Speicherzusage
ist daraus nicht abgeleitet.
Offen bleiben insbesondere die Python-Modelllesungen beim Sammeln zusätzlicher
Hauptpfadknoten in `publication_dataset()` und weitere globale Orchestrierung.

Schema 107 sammelt diese zusätzlichen Hauptpfadknoten nun aus den Modelldateien
im Worker. Die bisherige konservative Publikationsauswahl wird unverändert
weiterverwendet; Python übergibt Modellpfade und erhält die geprüfte Auswahl.
1.332 verschiedene Python-Fälle (74 neue) und 64 Rust-Tests bestehen.
Details und reale Abnahme:
[native-publication-model-files.md](native-publication-model-files.md). Im Acht-Fluss-Paar bleiben
608 öffentliche Dateien sowie alle 117 Exportantwortframes bytegleich. Python-
Modelllesungen sinken von acht auf null. Die Auswahl-Anfrage sinkt um
96,195 Prozent; einschließlich des weiterhin nötigen Datensatzexports sinkt
der gesamte Publikationsverkehr um 0,398 Prozent. Die Aufrufzahl bleibt 118.
Offen bleiben insbesondere die Übertragung der Auswahl-IDs und der anschließende
Datensatzexport in die globale Python-Ansicht sowie weitere globale Adapter.

Schema 108 bündelt Auswahl und Datensatzexport in einer temporären, blockweise
geprüften Übergabedatei. Die Auswahl-ID-Listen bleiben im Worker; Python baut
die weiterhin benötigte globale Ansicht aus denselben Datensatzblöcken auf.
Längen-/Hashprüfung, Reihenfolge, Zahlen und Aufräumen sind integriert.
1.401 verschiedene Python-Fälle (69 neue) und 64 Rust-Tests bestehen. Details
und reale Abnahme: [native-publication-export.md](native-publication-export.md).
Im Acht-Fluss-Paar bleiben 608 öffentliche Dateien, die geordnete Auswahl und
die Inhalte aller 117 Datensatzblöcke gleich. Publikations-RPCs sinken von
118 auf einen; einschließlich der 41.080.258 Byte großen Übergabedatei sinkt
der logische Transfer um 20,061 Prozent. Die Datei wird danach entfernt.
Offen bleibt insbesondere die globale Python-Datenansicht für weitere Adapter.
