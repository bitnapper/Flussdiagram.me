# Schrittweise Migration von Python nach Rust

> [Archiv der Migrationsnachweise](migration-proofs/README.md)

> Historischer Implementierungsüberblick: [Migrationsstand 19. Oktober 2026](rust-migration-status-20261019.md).
> Die ursprünglichen Planabschnitte unten sind keine aktuelle Liste offener Implementierungsaufgaben.

Ziel und Prioritäten am 19. Oktober 2026 auf Benutzerwunsch präzisiert:
[Produktiver Rust-Kern und bewusste Python-Werkzeuge](rust-core-roadmap.md).
Die historische Phasenplanung stammt vom 12. Oktober 2026. Ausgangspunkt ist die
[Projektprüfung](project-review-2026-10-11.md). Dieser Plan schaltet noch keine
Komponente um. Python bleibt die Referenzimplementierung und der funktionsfähige
Fallback, bis jede einzelne Rust-Komponente die unten genannten Kriterien erfüllt.
Das Endziel ist ein zusammenhängender produktiver Offline-Build von PBF zu
Gewässermodell, GeoJSON, SVG, Manifest und Katalog in Rust. Python bleibt für
Referenz-/Vergleichstests, Messung, Datenbeschaffung, Analyse und geeignete
administrative Helfer erhalten. Eine vollständige Entfernung aller Python-Dateien
ist ausdrücklich kein Ziel. Messungen größerer realer Builds bestimmen nun die
nächsten Schritte; Sprachwechsel kleiner Nebenarbeiten haben keine eigene Priorität.

Nächster geschlossener Kernschritt: [Native Cachevorbereitung vor der Materialisierung](native-cache-preparation.md), Worker-Schema 117.

## Grenzen und Reihenfolge

Die Webseite bleibt JavaScript; Makefile und schlanke Shell-Skripte können bleiben.
Zu portieren bzw. zusammenzuführen sind die noch nötigen Komponenten des
produktiven Rust-Kerns. Netzwerk-/Wikidata-Werkzeuge, Tests, Benchmarks und
Analysehelfer sind keine pauschale Portierungsliste. Webressourcen-Kopieren und
Versionieren werden zugunsten des Kernpfads zurückgestellt. `osmium-tool` bleibt
zunächst der externe PBF-Adapter; GEOS/PROJ dürfen native Laufzeitabhängigkeiten bleiben. Es wird kein neues Server-Backend, Datenbanksystem oder
allgemeines Plugin-Framework eingeführt.

| Phase | Bestehende Grenze | Inhalt und Voraussetzung |
| --- | --- | --- |
| 0 | `osm.py`, `model.py`, `pipeline.py`, Metriken | Eingabe-/Ausgabeverträge, Referenzkorpus und Vergleichslauf festhalten; offene Darstellungsfixes getrennt abnehmen. |
| 1 | `graph.py` → `GraphResult` | Kleiner Rust-Prototyp für Graphaufbau, Kantenlängen und Richtungsstimmen. Python-Hydrologie bleibt bestehen. Transport und NetworkX-Rekonstruktion mitmessen; eine langsame Übergangsschnittstelle bei der weiteren Migration gezielt abbauen. |
| 2 | Hauptkomponente, Mündung, Hauptpfad | Kürzeste Verbindung auf dem ausgewählten Hauptpfad, Distanzen und Richtung portieren. Gleichstände vorher festlegen und separat testen. Seitenläufe bleiben aus der Hauptlauflänge ausgeschlossen. |
| 3 | `passages.py`, `crossings.py`, Wasserflächen | Den tatsächlich langsamsten Geometrieschritt einzeln umstellen. Inseln, Randkontakte, ungültige/unvollständige Geometrie und Mehrfachdurchflüsse vergleichen. |
| 4 | `sources.py`, `terminal_connections.py`, `side_networks.py`, `transfers.py`, `hydrology.py` | Klassifikation pro fachlich abgeschlossener Funktion umstellen. Identität und gerichtete Topologie erhalten; Namen oder `waterway=canal` ersetzen keinen Anschlussbeleg. |
| 5 | `geojson.py`, Manifest/Katalog/Kacheln, `connected_waterbodies.py` | Statische Artefakte und See-Anschlüsse übernehmen; Q-/R-/W-Identitäten, Karten-Highlighting und Auswahl müssen kompatibel bleiben. Reihenfolge dieser Schritte nach Messwerten anpassen. |
| 6 | `svg_renderer.py`, `metro_layout.py`, `waterbody_radial.py` | Gemeinsamen Renderplan und einzelne Serializer portieren. Alle Layouts, Labelkollisionen, Links, Kilometerangaben und Hell-/Darkmode visuell prüfen. |
| 7 | Nativer Regional-Build, Cache und Veröffentlichung | Verbliebene Modell-/Datensatz-Rundreisen messen und abbauen; produktive Auswahl, Auftrags-/Speichersteuerung, Cache, QA/Metadaten und Ausgabe in einem Rust-Build verbinden. Bestehende CLI-Verträge erhalten. Optionale Einzugsgebiete/Höhenprofile nur bei belegtem Bedarf; Wikidata-/Netzwerk-CLIs bleiben geeignete Python-Werkzeuge. |

Phase 1 ist bewusst ein begrenzter Machbarkeitsnachweis. Zeigt die bestehende
`build-metrics.json` stattdessen einen anderen dominierenden Schritt, wird dessen
kleinste stabile Grenze zuerst gewählt. Nach jedem Schritt neu messen; die Tabelle
ist keine Zusage, dass alle Komponenten durch Rust schneller werden.

## Phase 0: Nachweis vorbereiten

Der erste [Graph-/Modell-Referenzkorpus](graph-reference.md) ist umgesetzt.
Er prüft vorhandene Offline-Fixtures gegen einen eingefrorenen Python-Stand.
Er ersetzt noch nicht die reale PBF-Baseline, die ausstehenden Diagramm-Abnahmen
oder den Nachweis der Rust-Parität.

Die reale Baseline lässt sich mit dem neuen `make benchmark` in getrennten
Ausgabeordnern wiederholen. Konkreter Startbefehl und der bereitzustellende kleine
Bericht stehen unter [Python-Baseline](render-performance.md#reproduzierbare-python-baseline-vor-rust).

- Vorhandene Fixtures als eingefrorene, offline reproduzierbare Eingaben nutzen.
  Fehlende reale Regressionen ergänzen, jeweils mit Quelle, Abrufdatum und
  nachvollziehbarer Reduktion. Keine Live-Abfrage als Vergleichsgrundlage.
- Korpus umfasst gewöhnliche Flüsse und OSM-only-Identitäten, gleichwertige
  Pfade, benannte Quellzusammenflüsse, direkte Fortsetzungen, zurückkehrende
  Nebenläufe und einfache Kreuzungen. Bestehende Rhumekanal-/Mühlengraben-
  Fixtures sowie Oderteich/Eckertalsperre sind Ausgangspunkte.
- Reale Fälle Eckergraben, Große Söse/Morgenbrodstaler Graben, Rehberger
  Graben/Grüne Wasser, Oder/Oderteich und Oker-Grane-Stollen prüfen, soweit
  reproduzierbare Eingaben vorliegen. Fehlende Fixtures ausdrücklich als Lücke
  erfassen; offene #290/#313/#253 bleiben sichtbar.
- Baseline mit denselben PBFs, Auswahl, Renderoptionen, Workerzahlen und derselben
  Maschine erfassen. Kleine Einzelgewässer und große Fälle getrennt betrachten.
  Wiederholte Läufe mit mindestens drei Messungen und Median; Laufzeit,
  Spitzen-RAM, Transportaufwand und Artefaktgröße aufzeichnen. Vollständiger
  Deutschland-/DACH-Lauf erst für aussichtsreiche Kandidaten.
- Öffentliche JSON-Verträge erhalten. Für die interne Rust-Grenze erstmals eine
  explizite Protokollversion definieren; bestehende fachliche Schemas nicht
  vorsorglich umnummerieren.

## Schnittstelle und Fallback

Für den ersten Prototyp genügt ein Rust-Worker mit versionierter JSON-Ein- und
Ausgabe über Standard-Ein-/Ausgabe. Ein Worker pro vorhandenem Build-Prozess kann
über mehrere Gewässer bestehen bleiben. Keine zusätzliche unkontrollierte
Parallelisierung über `--jobs` hinaus. Prozessstart, Übertragung, Speicher und
Rekonstruktion zählen vollständig zur Messung. Falls diese Grenze nicht trägt,
wird eine direkte Bindung gesondert bewertet; nicht beide Varianten vorsorglich bauen.

Die internen Verträge bewahren OSM-IDs verlustfrei als Ganzzahlen, Way-Knoten- und
Relationsmember-Reihenfolge, fehlende Werte als fehlende Werte sowie Einheiten:
Koordinaten lon/lat in WGS84, Kantenlängen in Metern, Modellkilometer ab Mündung.
`main_path` bleibt intern Mündung→Quelle, GeoJSON Quelle→Mündung. Rust darf
Inputdaten nicht stillschweigend korrigieren. Numerische Ausgabe muss endlich und
schema-valid sein; ungültige Ergebnisse sind ein Fehler.

Die geplante allgemeine Auswahl ist klein und ausdrücklich: `python` (anfänglicher Standard),
`rust` (strikter Entwicklungs-/Testlauf), `compare` (beide gegen denselben Input,
veröffentlicht Python) und später `auto` (Rust mit Python-Fallback). Diese Optionen
sind noch nicht allgemein implementiert. Nur der eigenständige Katalogprototyp
unterstützt bereits `--geometry-backend python|rust|compare`; der normale
Regional-Build bleibt Python. `auto` ist noch nicht implementiert.
Ein fehlender Worker, Timeout, Absturz,
Protokollfehler oder ungültiges Resultat führt in `auto` zur vollständigen
Wiederholung der betroffenen Komponente mit unveränderten Eingaben in Python.
Kein teilweise befülltes Rust-Resultat wird weiterverwendet. Im strikten Modus
bleibt der Fehler sichtbar. Vergleichsabweichungen werden nicht als Erfolg kaschiert.

Fallbacks erscheinen mit Komponente, Backend-Version und Grund in Log und
Build-Report. Vergleichsdiagnosen bleiben lokale Prüfartefakte. Rust- und
Python-Ausgaben werden zunächst in getrennten Verzeichnissen erzeugt; erfolgreiche
Resultate werden erst nach Validierung atomar übernommen. Netzwerkaufrufe und
Wikidata-Schreibaktionen gehören nicht in den Vergleichslauf.

## Abnahmekriterien je Komponente

1. **Fachliche Parität:** Identitäten, ausgewählte Hauptpfadknoten, Quelle/Mündung,
   Anschlussrollen, Ereignisreihenfolge, Side-Stream-Zuordnung und QA-Status stimmen
   exakt überein. Sortieren darf keine Reihenfolgeabweichung verstecken.
2. **Zahlen:** IDs und Zähler exakt; Längen/Koordinaten nur innerhalb vorab
   dokumentierter, durch das verwendete Verfahren begründeter Toleranz. Es gibt
   keine pauschale Prozenttoleranz für die gesamte Hydrologie. Zuerst möglichst
   dieselben geodätischen/geometrischen Verfahren verwenden. Darstellung rundet,
   fachliche Vergleiche verwenden Rohwerte.
3. **Artefakte:** Alte gespeicherte Modelle bleiben lesbar, JSON-Roundtrips,
   GeoJSON-Identitäten, Q-/R-/W-Links, Browserauswahl und QuickStatements bleiben
   korrekt. OSM- und Flussdiagram.me-Referenzen bleiben getrennt. SVGs zusätzlich
   in allen Layouts und beiden Farbmodi prüfen; rein textuelle Gleichheit reicht
   für Labelplatzierung nicht aus.
4. **Ausfalltests:** Nicht installiertes Rust, Timeout, Absturz, beschädigte Antwort,
   inkompatible Version und fehlende Daten werden gezielt ausgelöst. Python muss
   denselben gültigen Komponentenoutput erzeugen wie ein reiner Python-Lauf.
5. **Leistung:** Zielverbesserung und zulässigen RAM-Bedarf anhand der Baseline
   festlegen. Transportkosten und Rückschritte im Gesamtlauf offen dokumentieren;
   kein Wechsel aufgrund isolierter Rust-Mikrobenchmarks. Eine langsamere
   Komponente kann zum notwendigen Rust-Kern gehören, benötigt vor der
   Standardumschaltung aber eine bewusste Bewertung des Rückschritts.
6. **Freigabe:** Gesamte bestehende Suite, neue Paritäts-/Fallbacktests und Paket-
   installation bestehen. Produktionsvergleich mit aktuellem PBF und Abnahme der
   betroffenen realen Ansichten abschließen. Ein dokumentierter Vergleichsbericht
   mit Eingabehashes, Versionen, Abweichungen und Messwerten gehört zum jeweiligen PR.

Bekannte Python-Fehler werden vorab oder separat korrigiert und auf beiden Seiten
getestet. Ein Unterschied wird nicht allein deshalb akzeptiert, weil Rust plausibler
aussieht. Ohne explizite fachliche Entscheidung bleibt Python der Referenzpfad.

## Cache, Installation und Rückkehr

Vor produktiver Nutzung erweitert `build_cache.py` den Fingerprint um gewählte
Komponente, Backend-/Algorithmusversion, Protokollversion und Rust-Binary-Inhalt.
Das erfolgreiche tatsächliche Backend wird im Zustand dokumentiert. Ein
Fallback-Ergebnis darf nicht als Rust-Paritätsnachweis oder unbemerkt als
erfolgreicher Rust-Cache gelten. Vergleichsläufe umgehen passende Rendercaches.
`--resume` bleibt ungeeignet, um Backendwechsel zu validieren.

Python samt seinen benötigten Abhängigkeiten bleibt installierbar und wird weiter
in CI getestet. Rust ist zuerst optional; der reine Python-Installationsweg darf
weder Compiler noch Binary verlangen. Vor Verteilung stehen unterstützte Systeme,
Binary-/Quellinstallation und die offene Lizenzentscheidung #179 fest.
Die vorhandenen CLI-Namen bleiben gültig. Ein eigenständig ausführbarer Rust-Build
kann dünne Python-Kompatibilitätswrapper behalten; der produktive Kern benötigt
keine Python-Modelle oder Python-Auflösung nativer Bibliotheken mehr. Die Auswahl
des Standards erfolgt erst nach der dokumentierten Gesamtabnahme.

Jeder geschlossene Schritt bekommt einen eigenen PR. Die aktuelle Reihenfolge
lautet: größere reale Profile für frische und inkrementelle Builds, danach die
gemessenen Daten-/Modellübergaben und die zusammenhängende Kernsteuerung.
 Zuerst Vergleichsmodus, dann ausdrücklich
freigegebene Nutzung mit Fallback; Python bleibt bis zur dokumentierten Abnahme
und erfolgreichen realen Build-Vergleichen erhalten. Die Entfernung einer
Python-Komponente erfordert anschließend eine separate Entscheidung mit
Rollbackstrategie, nicht nur bestandene Einzeltests. Auch nach einer Rust-
Standardumstellung bleibt der explizite Python-Pfad verfügbar, solange er als
Fallback vereinbart ist.

**Katalogabnahme:** Der direkte Rust-PBF-Import mit vollständigem Katalogexport hat die reale DACH-Abnahme bestanden: 122.464 exakt kanonisch gleiche Features und identische Objektzahlen in sechs Läufen. Import plus Export benötigen im Median 60,85 statt 248,36 Sekunden (Faktor 4,08). Der optionale Speichervergleich `--measure-memory` misst nun frische Backendprozesse einschließlich osmium; der reale DACH-Bericht bestätigt den geringeren Speicherbedarf. Verfahren, Grenzen und Aufruf sind im [Katalog-Migrationsnachweis](catalogue-migration.md) dokumentiert.

Der eigenständige Katalogexport ist über `flussdiagramme-catalogue --backend rust` ausdrücklich auswählbar; `--backend python` bleibt der explizite Fallback. Der reale Speichervergleich bestätigt 7,77 statt 17,60 GiB abgetastete RSS-Spitze und weiterhin Katalogparität. Im Regional-Build würde ein zusätzlicher Katalogworker doppelt importieren, während Hydrologie den Python-Datensatz weiter benötigt. Die vollständige Datensatzgrenze einschließlich Node-Tags und Objektordnung und die darauf aufbauende Graphkonstruktion sind als separate Nachweise vorbereitet. Filter/Referenzergänzung bleiben vorerst osmium; Unicode-Referenzkonfiguration und Orchestrierung bleiben Python. Der normale Build bleibt unverändert, bis die jeweilige Integration separat abgenommen wurde.



**Datensatz, Graph und Hauptauswahl:** Der [vollständige native Importnachweis](dataset-migration.md) erhält Node-Tags, Way-/Relationsdaten und die erste Einfügeposition jedes Objekts. Die [native Graphkonstruktion](graph-migration.md) baut darauf direkt im selben Prozess auf: Haupt-Way-Zuordnung, Kanten, WGS84-Längen und Richtungsstimmen. Die [native Hauptauswahl](main-path-migration.md) übernimmt nun Komponentenerkennung, gewichtete Komponentenwahl, Mündung und Hauptpfad; ein temporärer Python-Adapter erhält noch die NetworkX-View-Ordnung. Kleine echte PBFs und die acht eingefrorenen Referenzen prüfen die Parität mit der übrigen Python-Hydrologie. Der Vergleichsexport bleibt experimentell und wird nicht in den Regional-Build eingebaut. Die [native Terminalprüfung und Hauptpfaddistanzen](stem-migration.md) bilden die nächste nachgewiesene Grenze; Geometrieveto und inverse Kanalklassifikation bleiben Python. Die [native direkte Ereigniszuordnung](path-events-migration.md) wertet die gemeinsame Merkmalsliste aus und erhält Endpunkttypen, Kilometerwerte und Ereignisordnung. Die [native Netzwerkknotenprojektion](network-projection-migration.md) erhält Zugehörigkeit, Herkunft, Reihenfolge und den exakten Segmententscheid. Die [native Kreuzungserkennung](crossings-migration.md) erhält Brücken-/Aquäduktklassifikation, Schnittpunktauswahl, Kilometerwerte und Way-Ordnung; die bisherige WGS84-Längenberechnung und Tunnel-Tag-Normalisierung bleiben dabei Übergangsarbeiten im Adapter. Die [nativen Way- und Bauwerksrelationsereignisse](structure-events-migration.md) erhalten Trefferintervalle, Wasserflächen-Randzuordnung und den Ersatz von Mitglieds-Ways durch Relationen. Die [native abschließende Staumauerzuordnung](dam-boundaries-migration.md) erhält untere Abschnittsgrenzen, stabile Gleichstände und Herkunft bei Node-, Way- und Relationsereignissen. Die [native Knoten-/Punktlageerkennung von Durchflussabschnitten](passage-nodes-migration.md) übernimmt gemeinsame Knoten, geschlossene Außen-/Innenringe, Stromschnellen und geordnete Intervalle für Hauptpfad und Nebenrouten. Die [native Polygonstufe](passage-polygons-migration.md) übernimmt nun auch Ringzusammensetzung, Overlay und Schnittpunktprojektion über die zur Referenz passende GEOS-C-API. Die getrennt wählbaren Durchflussstufen können damit ohne Python-Geometrieausführung geprüft werden. Die [native Quell-/Mündungsflächenwahl](terminal-waterbodies-migration.md) erhält nun auch die unterschiedlichen Kontakt-, Vollständigkeits- und Rangfolgeregeln einschließlich Feuchtgebieten und Mitglieds-Way-Unterdrückung. Die [native Quellklassifikation](source-classification-migration.md) übernimmt auch benannte Quellzusammenflüsse, deren Gruppierung und die Quellbeschreibung. Die [native gerichtete Endpunktwahl](endpoint-connections-migration.md) übernimmt Mündungsgewässer, deren Uferseite und eindeutige Quellfortsetzungen. Die [native Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) erhält nun auch die gerichteten Anschlussbelege und die ursprüngliche Astidentität. Die [native Terminalkontext-Zuordnung](terminal-context-migration.md) übernimmt Elterngewässer-Beschreibungen und lokale Quell-/Mündungsgeometrie. Der [native gerichtete Seitennetzgraph und die Rückkehrpfade](side-paths-migration.md) erhalten jetzt Nachbar-/Vorgängerordnungen, kürzeste Routen, begrenzte Alternativen und Diagnosen. Die [nativen Astprimitive](branch-topology-migration.md) übernehmen Asttyp, Uferseite und gerichtete erste/letzte Anschlussrollen einschließlich Transfer-Uferseiten. Die [native Seitennetz-Pfadgruppierung](side-groups-migration.md) erhält nun auch transitive Überschneidungen, die genaue Zusammenführungsreihenfolge, die ursprünglichen Pfadobjekte und die Python-Set-Historie über einen geprüften Replay-Adapter. Die [native Seitennetz-Identität und Metadatenwahl](side-metadata-migration.md) erhält Relationsrangfolge, vollständige Routenmitgliedschaft, anonyme Vetos und Metadatenprioritäten. Die [native Nebenroutenzusammensetzung](side-routes-migration.md) erhält Anschlussreihenfolge, erste maximale Repräsentanten, physische Seitendistanzen und alternative Abschnitte. Die [nativen Untergrundabschnitte](underground-runs-migration.md) erhalten nun auch Mindestlängen, Tagregeln und Projektion gemappter Haupt-/Nebenläufe. Die [nativen geodätischen Untergrundflags](underground-flags-migration.md) erhalten nun auch direkte Way-Längen, Relationskomponenten und die exakte Schwellenentscheidung über die zur Referenz passende PROJ-C-API. Die [exakte native Graphgeodäsie](exact-graph-geodesy-migration.md) übernimmt dieselbe PROJ-Runtime auch für Raw-/PBF-Graphen; Kantenlängen werden nun bitgenau geprüft. Die [native Transfererkennung](transfers-migration.md) erhält gerichtete Relationsgraphen, externe Anschlussidentitäten, Repräsentanten und Transfermetadaten. Inverse Kanalorientierung, Seitenereignisse, weitere Flächenmetadaten und finale Modellzusammensetzung bleiben noch Python. Eine große JSON-Datensatzrückübertragung ist keine geplante produktive Integration.

**Dateischreiber:** Die [nativen Manifest-/GeoJSON-Dateischreiber](artifact-writers-migration.md) sind nach Wiederherstellung vollständig implementiert. Ausgaben werden erst nach erfolgreicher Dekodierung und im Compare-Modus nach Byte-Vergleich atomar übernommen. Python bleibt Standard; CI-Freigabe ist separat erforderlich.

**Pipeline-Auswahl:** Die [gemeinsame Modell-Backend-Auswahl](pipeline-backends-migration.md) verbindet die nachgewiesenen Modellstufen mit CLI und seriellen/parallelen Regional-Workern. Backend-/Worker-/Runtime-Hashes schützen den inkrementellen Cache. Compare umgeht ihn. Darstellung und verbleibende Regional-Orchestrierung bleiben Python.

**Statische Artefakte und stehende Gewässer:** Der [native RiverModel-JSON-Schreiber](model-json-migration.md), [Webindex und Katalogkacheln](catalogue-tiles-migration.md) sowie die [verbundenen stehenden Gewässer](connected-waterbodies-migration.md) sind implementiert. Rust berechnet Geometrie, Messwerte und belegte Anschlussrichtungen und schreibt die JSON-Artefakte; der [radiale SVG-Renderer](radial-svg-migration.md) berechnet inzwischen auch See-Layout und SVG-Ausgabe nativ. Der gemeinsame Fluss-Renderplan und die compact/wide/metro-Renderer bleiben die nächste Darstellungsgrenze. Python bleibt Standard.
