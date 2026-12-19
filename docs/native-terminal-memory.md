# Direkter Eingang für Quell- und Mündungsflächen

Die native Modellberechnung hat bisher bei jeder Quell-/Mündungsprüfung alle
Knoten, Ways und Relationen des Fluss-Teildatensatzes in `serde_json::Value`
überführt. Der interne Dispatcher hat diesen Baum unmittelbar wieder in den
typisierten Request der Gewässerflächenauswahl deserialisiert. Die Prüfung
erfolgt mindestens für Quelle und Mündung; die Terminalprüfung kann zusätzliche
Aufrufe auslösen.

Der gehaltene Modellpfad baut nun diesen typisierten Request direkt auf.
Die vorhandene Auswahlfunktion samt Validierung, Reihenfolge, Ringregeln,
Mitgliedsunterdrückung und Sortierung bleibt gemeinsam mit dem JSON-Protokoll
in Verwendung. Es werden weder Kandidaten vorab abgeschnitten noch Geometrien
oder OSM-Rollen umgedeutet. Der externe Schema-19-Aufruf bleibt unverändert.

Das entfernt die vollständigen temporären JSON-Bäume dieses Eingangs.
Typisierte Kopien der Koordinaten, Ways, Tags und Relationsmitglieder sowie
die Suchindizes der Auswahl bleiben bestehen. Andere JSON-Rundreisen der
Modellberechnung sind von dieser Änderung nicht betroffen.

Anlass ist ein serieller Q1644-Lauf auf dem DACH-Datensatz: vor dem Modell
rund 10,79 GiB RSS, bis zum Ende von `start` rund 16,60 GiB RSS und später
21,00 GiB Prozesshöchstwert. Diese Phasenmessung weist den Anteil einzelner
Unterfunktionen nicht aus. Die Änderung beseitigt einen nachgewiesenen
Kopierpfad, ist aber noch kein gemessener DACH-Speichergewinn und keine
vollständige Behebung der bisherigen Abbrüche.

Der neue Rust-Vergleichstest prüft den direkten Eingang gegen den bisherigen
JSON-Request für Quelle und Mündung, unterschiedliche Mitgliedsrollen,
fehlende Referenzen und fehlende Ways. Die vorhandenen Python-Referenztests
für Modellstart und Terminalflächen prüfen zusätzlich die fachlichen Ergebnisse.

Für einen Vorher-/Nachher-Vergleich Q1644 mit demselben PBF und einem Worker
in einen neuen Ausgabeordner berechnen. Ein bestehender Cache darf die
Modellberechnung nicht überspringen. Den bisherigen DACH-Ausgabestand erhalten.

## Punktobjekte in der Feature-Phase

Der nachfolgende Q1644-Lauf mit denselben DACH-Objektzahlen zeigte nach der
Terminaländerung 2,74 statt 7,04 Sekunden für `start` und rund 11,48 statt
16,60 GiB RSS am Phasenende. Der gesamte Prozesshöchstwert blieb mit
21,04 statt 21,00 GiB praktisch unverändert. In `features` stieg der RSS
anschließend von 11,48 auf 16,69 GiB. Das sind einzelne Phasenmessungen;
sie weisen keine Speicheranteile einzelner Unterfunktionen nach.

Der gehaltene Feature-Pfad erzeugt nun auch für die Netzpunktprojektion keine
vollständigen JSON-Kopien aller Knoten, Way-Knotenlisten und
Relationsmitgliedschaften mehr. Er erstellt direkt den typisierten Request
und verwendet dieselbe Schema-13-Projektionsfunktion samt Validierungen.
Nur die kleineren Modelloptionen, Regeln und Hauptlaufsegmente werden weiterhin
als JSON übergeben. Die früh erzeugte `plain_ways`-JSON-Liste entfällt ebenfalls.

Knoten und Tags, Way-Knotenlisten sowie Relationsmitgliedschaften werden
weiterhin typisiert kopiert. Es werden keine Kandidaten ausgefiltert.
Relationsreihenfolge, Behandlung fehlender Mitglieder, bereits zugeordneter
Punkte, Regelpriorität, Gleitkommaarithmetik und die Auswahl bei gleichen
Projektionsabständen bleiben unverändert. Externe JSON-Aufrufe verwenden
weiterhin denselben bisherigen Eingang.

Ein Rust-Vergleichstest prüft direkten und JSON-Eingang einschließlich
fehlender Mitglieder, mehrfacher Mitgliedschaften, unterschiedlicher
Relationsreihenfolge, bereits zugeordneter Punkte, leerer Segmente sowie
ungültiger IDs, Segmente und Regeln. Modell-Feature-, Netzwerkprojektions-
und vollständige Modelltests vergleichen zusätzlich mit der Python-Referenz.

Der Speichergewinn dieses zweiten Schritts ist noch nicht am DACH-Datensatz
gemessen. `transfers`, `branches`, Parallelitätswahl und Speicherfreigabe
zwischen Modellen sind nicht Teil dieser Änderung.

## Unterphasen und Kennung des laufenden Binary

Der native Build schreibt beim Start eine `Rust: runtime`-JSON-Zeile mit
Executable-Pfad, SHA-256, Paketversion und `feature_trace_schema: 1`. Dieselbe
Kennung steht unter `runtime` in Zwischen- und Abschlussbericht. Unter Linux
wird `/proc/self/exe` gehasht, also das laufende Binary auch dann, wenn sein
Dateipfad inzwischen ersetzt wurde. Die Paketversion allein identifiziert
keinen Commit; der SHA-256 lässt sich mit dem gebauten Binary vergleichen.

Mit `FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` erscheinen zusätzlich
`features_step_begin` und `features_step_end` mit Fluss-ID und `details.step`:
`passage_input`, `passage_nodes`, `polygon_route`, `passage_polygons`,
`network_projection`, `structure_input`, `structure_events`, `crossing_input`,
`crossings`, `dam_boundaries`. Am Ende stehen Dauer in Sekunden und Status
`ok` oder `error`. Bei Prozessabbruch kann die Endzeile fehlen. Vorbereitung
und Auswertung der JSON-Eingaben werden getrennt gemessen; für die typisierte
Netzprojektion wird der gesamte Aufruf gemessen.

RSS, bisheriger Prozesshöchstwert und Swap sind weiterhin **prozessweite**
KiB-Momentaufnahmen, keine Heap-Belegung einzelner Funktionen oder Threads.
Die Endmessung eines Eingabeschritts erfolgt, solange dessen Ergebnis lebt.
Kurzzeitige Spitzen zwischen Messpunkten können im RSS fehlen; der Höchstwert
ist kumulativ. Mehrere Worker können sich überlagern. Ein serieller Q1644-Lauf
in einem neuen Ausgabeordner erlaubt deshalb die klarere Zuordnung.

Ohne eingeschaltete Speicherdiagnose entstehen keine Unterphasen-Logs oder
zusätzlichen Zeit-/Prozessabfragen in diesen Schritten. Die Binary-Kennung
wird unabhängig davon einmal pro Build protokolliert. Die Diagnose ändert
weder die Modellregeln noch die veröffentlichten Flussdateien. Sie ist noch
keine Behebung oder ein Nachweis des DACH-Speicherproblems.

## Direkte Eingaben für Verbindungen und Transfers

Der Q1644-DACH-Lauf mit Unterphasen-Diagnose zeigte am Ende von `features`
11,63 GiB RSS, nach `connections` 16,74 GiB und nach `transfers` 19,66 GiB.
Die Passage-Eingabe erreichte vorübergehend 15,12 GiB. Die PBF-Objektzahlen
unterscheiden sich vom vorigen Lauf; daraus folgt kein kontrollierter
Vorher-/Nachher-Vergleich. Der gesamte Prozesshöchstwert lag bei 20,92 GiB.

Der Modellpfad für Endpunktverbindungen und Terminalzuordnungen baut nun die
typisierten Requests direkt aus dem gehaltenen Datensatz. Die vollständigen
JSON-Knoten-, Way- und Relationslisten entfallen. Die externen Schema-22- und
Schema-24-Eingänge und der direkte Eingang verwenden dieselben bestehenden
Auswahl- und Validierungsfunktionen. Reihenfolge, Tags, fehlende Mitglieder,
Relationsindex und die Priorität stehender Gewässer bleiben erhalten.

Auch Transfer-Vorbereitung und -Auswertung verwenden direkt typisierte
Datensatzkopien. Zwischen beiden Phasen wird kein vollständiger Datensatz als
JSON-Request gehalten oder geklont. Der kleine Options-Request und die
Transfergraphen/Komponentenansichten bleiben JSON; die vorbereiteten Graphen
werden in den abschließenden Request verschoben. CPython-kompatible
Iterationsreihenfolge, Geodäsie, Pfadauswahl und Fehlerprüfungen bleiben erhalten.

Dies entfernt nachgewiesene Kopierpfade, ist aber kein Zero-Copy-Umbau:
Koordinaten, Ways, Tags und Relationsmitglieder werden weiterhin typisiert
kopiert. Ein Speichergewinn am DACH-Datensatz ist noch nicht gemessen.
Für den Vergleich denselben PBF-Stand, einen Worker und einen neuen
Ausgabeordner verwenden; `connections`, `transfers`, Prozesshöchstwert und
Speicher nach Modellfreigabe vergleichen.

## Direkte Eingaben in der Branch-Komposition

Nach dem Umbau von Verbindungen und Transfers blieb im Q1644-Einzellauf der
Prozesshöchstwert bei rund 20,91 GiB. Der RSS stieg zwischen `side_networks`
und `branches` von 12,20 auf 19,99 GiB. Das lokalisiert den Anstieg in dieser
Phase, aber nicht seinen Anteil pro Unterfunktion.

Die Branch-Komposition hielt alle Knoten, Ways und Relations-Tags des
Fluss-Teildatensatzes als JSON für die direkten Seitenarme. Während diese
Listen noch lebten, erzeugte die Seitenereignis-Komposition weitere volle
Listen, einschließlich Knoten-Tags. Die Requests kopierten diese JSON-Bäume
vor der Deserialisierung in typisierte Strukturen erneut.

Beide Eingänge bauen nun unmittelbar typisierte Requests aus dem gehaltenen
Datensatz. Direkte Seitenarme und die Vorbereitung der Seitenereignisse
verwenden weiterhin dieselben Schema-42- bzw. Schema-41-Algorithmen samt
Validierungen. Reihenfolgen, Mitgliedschaften, Tag-Werte, Ereigniszuordnung,
CPython-kompatible Knotenmengen und Summierungsmodus bleiben erhalten.
Die externen JSON-Schnittstellen bleiben unverändert.

Typisierte Kopien sowie JSON für Modelloptionen, Graphkanten und Ergebnisse
bleiben bestehen. Passage-/Polygonberechnung und Untergrundlogik wurden nicht
umgestellt. Die Änderung entfernt zwei vollständige JSON-Kopierpfade; ein
DACH-Speichergewinn muss mit demselben PBF, einem Worker und einem frischen
Ausgabeordner gemessen werden. Die vorhandenen Referenztests decken direkte
Seitenarme, Ereignisse/Zuflüsse an Seitenarmen, Untergrundabschnitte, Fehlerfälle
und vollständige Modelle ab.


## Finalization after the river loop

The regional index, area index and model pool are released before standing-water
and site publication. The raw regional dataset remains available until both
publishers finish. Catalogue requests and the final report take ownership of
large JSON trees instead of retaining an extra serialized copy.

A bounded number of `Rust: finalization <phase> started/completed` lines now
reports elapsed time, current RSS, peak RSS and swap even with
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=0`. Phases cover the waterbody plan/artifacts,
manifest, catalogue/tiles, website object index/HTML/sitemaps, installation,
dataset release and report writing. An interrupted phase has a start but no
completion line. These are checkpoints, not continuous memory sampling or an
RSS limit; a high-water RSS reading cannot locate a peak within a phase.

With detailed tracing enabled, `finalization_river_state_released` and
`finalization_dataset_released` additionally report retained-store accounting.
Dropping allocations does not guarantee that the allocator immediately returns
all resident pages to the OS. Small fixture parity tests do not establish DACH
peak memory or prove that a SIGKILL was caused by the OOM killer.


## Catalogue and standing-water plan ownership

The DACH run after #536 completed publication, but `waterbody_plan` increased
sampled RSS plus swap from about 18.8 to 26.8 GiB. The catalogue builder now
releases the all-node membership set after grouping and moves feature/property/
geometry trees into their containers. It also moves the completed catalogue into
the response instead of serializing another copy of the whole tree.

Standing-water preparation releases the river spatial index and line geometries
before collecting fallbacks. Fallback geometries are moved from the consumed
catalogue; records, findings and fallbacks are moved into the result. Selection,
geometry predicates and the JSON result contract remain unchanged. The retained
source, typed preparation records and GEOS geometry still consume memory; this
change is not a fixed RSS cap or a measured DACH memory reduction.


## Standing-water artifact publication

The subsequent DACH log (`build-dach-538.log`) sampled 21.6 GiB RSS plus swap
at the start of `waterbody_artifacts` and 27.6 GiB at its end. The native
caller now preserves only the waterbody features and findings needed for
installation, releases the full prepared plan after encoding, and moves the
encoded string into the publication request.

The publisher drops input JSON strings after parsing. It indexes borrowed
fallback geometry nodes instead of encoding and decoding the entire fallback
map into another JSON tree. Each connection converts only its own fallback.
Numeric-range validation still covers unused fallbacks, preserving the previous
failure contract. Ordered JSON output and publication schema 111 are unchanged.

`waterbody_encode` and `waterbody_publish` now divide the existing artifact
phase into two always-on timing/memory checkpoints. The encode completion is
after releasing the original plan. Serialization and the ordered input tree
still consume memory; these changes do not impose an RSS cap. DACH savings
remain to be measured under comparable available-RAM conditions.
