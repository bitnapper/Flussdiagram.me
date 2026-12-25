> Aktueller Architekturentscheid: Der Build läuft ausschließlich in Rust.
> Python-/Compare-Backends und die doppelten Graph-, Hydrologie-, Layout- und
> Publikationsimplementierungen sind entfernt. Python bleibt für Erfassung,
> Verwaltung, Wikidata, GKZ, Höhen- und Betriebshelfer. Aussagen über eine
> dauerhafte Python-Referenz weiter unten sind historische Übergaben.

> Für den aktuellen Betrieb gelten [README.md](README.md), [REGIONAL.md](REGIONAL.md) und [ARCHITECTURE.md](ARCHITECTURE.md). Die [Projektprüfung vom 11. Oktober 2026](docs/project-review-2026-10-11.md) und der [ursprüngliche Rust-Migrationsplan](docs/rust-migration.md) dokumentieren frühere Projektstände. Frühere Designüberlegungen in dieser Übergabe sind keine Liste offener Implementierungsaufgaben.

# Projektübergabe: Flussdiagram.me

Dieses Dokument ist die Übergabe für neue Arbeitskontexte. Es hält **beschlossene Ziele**, den **aktuell implementierten Stand**, **bekannte Grenzen** und **bewusst aufgeschobene Themen** auseinander.

## Arbeitsregel für einen neuen Chat

1. Dieses `PROJECT.md` lesen.
2. Vor jeder Codeänderung die betroffenen Dateien **aktuell aus dem GitHub-Repo** lesen. Der aktuelle Repo-Inhalt ist die technische Source of Truth.
3. `SONDERFAELLE.md` ist Referenzmaterial für die Vielfalt realer Gewässertopologien, aber **kein pauschaler Implementierungsauftrag**.
4. Nur ausdrücklich beauftragte Änderungen umsetzen. Keine beiläufigen Refactorings oder „Verbesserungen“.
5. Nach Änderungen die tatsächlich geänderten Stellen prüfen und klar sagen, was getestet wurde und was nicht.

## Früherer Entwicklungsstand

Die SVG-Linkmodi `direct`, `host`, `none` und
`standalone`, GeoJSON- und Manifest-Ausgabe, der identitätsbasierte Spatial Catalogue sowie die statische
Leaflet-Webseite **Flussdiagram.me – World Wide Waterways** sind implementiert.
Ihre kanonische Basis-URL ist `https://flussdiagram.me/`; die gleichwertige
`www`-Subdomain wird auf Hosting-Ebene bereitgestellt. OSM und Wikidata sind im
Webseitenkopf direkt mit den jeweiligen Projekten verlinkt. Ab Zoomstufe 13
werden Katalogkacheln für den aktuellen Kartenausschnitt geladen. Detail-GeoJSON,
Modell und Diagramm werden erst bei Auswahl geladen; kein GeoJSON-Prefetch.
Ein regionaler PBF-Adapter
erzeugt den Catalogue offline über `osmium-tool`.
`flussdiagramme-regional-build` verarbeitet
mehrere PBFs in einem Lauf, rendert Q-/R-/W-Gewässer fehlertolerant aus kleinen
indizierten Teildatensätzen und erzeugt Manifest, Catalogue, Build-Report und
den vollständig statischen Webordner. `build-metrics.json` misst separat
PBF-Import, Katalog, Structural QA, Index, einzelne Flüsse und Finalisierung
und enthält den maximalen residenten Speicher des Hauptprozesses in MiB. Die
Messdatei trägt eine eigene Schema-Version. Die vollständigen Einzelmessungen
stehen verlustfrei in `build-metrics-details.json.gz`; `build-metrics.json`
enthält Summen und bis zu 100 langsame Fälle. Für jedes Gewässer werden Name,
Status, Vorbereitung, Renderzeit und deren Summe erfasst; `slowest_rivers` listet
die fünf langsamsten Fälle deterministisch nach Laufzeit und QID. Nach jedem
abgeschlossenen Gewässer meldet der Konsolenlauf dessen Zeit. Zum Abschluss
folgen die Gesamtlaufzeit und dieselbe Top-5-Liste. `total_build_seconds` misst
den eigentlichen Site-Build, `total_run_seconds` schließt beim CLI-Aufruf auch
den PBF-Import ein.
Bei direktem Aufruf mit geladenem Datensatz ist die PBF-Zeit `null`.
Mit `flussdiagramme-regional-build --jobs 2` werden zwei Gewässer zugleich
in eigenen Prozessen berechnet. Standard ist `--jobs auto`: Der Build lässt
einen CPU-Kern und 1 GiB verfügbaren Arbeitsspeicher frei, kalkuliert 512 MiB
je Worker und verwendet höchstens vier Prozesse. Bei unbekanntem RAM gelten
nur CPU-, Flusszahl- und Vier-Prozess-Grenze. Jeder Prozess
erhält nur den indizierten Teildatensatz eines Flusses; maximal `--jobs`
solcher Aufträge liegen gleichzeitig an. Manifest, Catalogue und Build-Report
werden anschließend geordnet im Hauptprozess erstellt. Die Messdatei enthält
bei Parallelbetrieb auch den maximalen residenten Speicher jedes
Workerprozesses; diese Prozesswerte sind weder addiert noch eine Messung des
gesamten Speichers zu einem Zeitpunkt. Eine sinnvolle Prozesszahl hängt vom
verfügbaren RAM und den Größen der Gewässer-Teildatensätze ab. Deshalb hält
`build-metrics.json` neben der tatsächlich verwendeten Prozesszahl auch den
angeforderten Modus und alle Grenzen der automatischen Auswahl fest.
`--region-bbox` kann den Standard-Batch
und Catalogue anhand echter Linienüberschneidungen auf ein Veröffentlichungs-
gebiet begrenzen, ohne ausgewählte Flussgeometrien abzuschneiden.
Build-Report-Schema 2 enthält außerdem eine einmalige Structural QA über die
bereits geladenen Waterway-Relations; ihre Findings bleiben unabhängig vom
Rendererfolg erhalten.
River-GeoJSON-Schema 2 liefert zusätzlich OSM-ID-basierte Geometrien für
Diagrammobjekte; die statische Webanwendung hebt diese bei Hover und
Tastaturfokus auf der Karte hervor. Der Manifest-Build akzeptiert ausschließlich
Schema 2 und validiert Struktur sowie OSM-Identitätsarrays dieser Objekte
vollständig, bevor er einen Fall veröffentlicht.
Die Geometrieauflösung für River-GeoJSON und Catalogue folgt verschachtelten
Relationsmitgliedern zyklussicher über einen gemeinsamen Helfer. Der Catalogue
behält dabei seinen gezielten Ausschluss von Mitgliedern mit der Rolle
`tributary`; die direkte Relationsprüfung der Structural QA bleibt unverändert.
Der SVG-Renderer berechnet Sichtbarkeit, Geometrie und globale Labelplatzierung
in einem internen `SvgRenderPlan`; Hauptlauf- und Ereignisebene werden durch
kleine Serializer ausgegeben. Das erzeugte SVG-Markup bleibt unverändert.
Passage detection and the closely related projection and boundary snapping of
dam and weir Ways live in `passages.py`; `hydrology.py` retains the model-build
orchestration.
Named-headwater formation and source-waterbody detection live in `sources.py`.
They consume the already classified first-order branches and the selected main
path respectively. The shared tag-only water-kind classification lives in
`water_features.py`; source and mouth selection remain separate. Directed
side-network recognition lives in `side_networks.py` and preserves OSM Way
order as the authoritative flow direction.

Verbundene stehende Gewässer erhalten inzwischen eigene Detaildaten, GeoJSON und
radiale Anschlussdiagramme sowie Such- und Karteneinträge. Beide Gewässertypen
teilen die Richtungspalette. Wikidata- und OSM-Messwerte werden mit Rangfilter und
Zusammenfassung angezeigt; berechnete Längen höchstens mit zwei Dezimalstellen,
Fläche und Umfang in Gewässerdaten nach oben auf zwei Dezimalstellen.
Der Wasserflächen-Faktenabgleich aus #361 ist enthalten.
`make build` führt Cleanup und vollständigen Build aus; `make incremental`
erhält Ausgaben und prüft Inhalte, Code und Optionen. `make update-pbf` und
`make upload` bleiben unabhängige Schritte. Ohne explizite Auswahl verwendet
das Update den DACH-Extrakt; eine konfigurierte Auswahl bleibt maßgeblich.

## Rust-Standard und Python-Referenz

Die Einzelgewässer-CLI wählt standardmäßig `--model-backend native`.
Der regionale PBF-Build verwendet standardmäßig `--build-engine rust`
und erzeugt Gewässermodelle, GeoJSON, SVG, Manifest, Katalog und den statischen
`site/`-Snapshot. Python bleibt für explizite Referenzläufe sowie für
Overpass, Wikidata, GKZ, Tests und Betriebshelfer im Einsatz.
Die [Übersicht der Python-Referenzpfade](docs/python-reference-callers.md)
beschreibt die verbleibenden Aufrufer.

Größere reale Profile, der Abbau von Datenrundreisen und die zusammenhängende
Buildsteuerung haben Vorrang vor Webressourcen-Kopieren/Versionieren.
Maßgeblich ist die [aktuelle Rust-Kern-Roadmap](docs/rust-core-roadmap.md).
Die [native Modellphasen-Profilierung](docs/native-model-phase-profile.md) sichert
die vollständigen Batch-Stufenzeiten vor dem inkrementellen Folgelauf. Sie dient
der Auswahl der nächsten Optimierung nach der kompakten Modellveröffentlichung;
überlappende Auftragssummen sind keine Batch-Wandzeit oder CPU-Messung.
Der daraus abgeleitete native Astaufbau bereitet die Untergrundtopologie einmal
je Gewässer statt je Abfrage vor; [Vertrag und Abnahme](docs/native-underground-preparation.md).
Der native Seitennetzaufbau verwendet gerichtete Kanten-, Way- und Relationsindizes
je Gewässer wieder; [Vertrag und Abnahme](docs/native-side-metadata-preparation.md).
Schema 117 berechnet native Cachefingerprints auf der gehaltenen PBF-Quelle;
gültige Treffer überspringen den Gewässerexport und die Python-Materialisierung.
Vertrag und Messung: [Native Cachevorbereitung](docs/native-cache-preparation.md).
Schema 118 berechnet Modell-QA auf dem gehaltenen Batch-Datensatz vor dessen
Freigabe; [Vertrag und Abnahme](docs/native-batch-qa.md).
Schema 119 schreibt modellabhängige Veröffentlichungs-Records vor Freigabe des
nativen Batch-Datensatzes; Metadaten- und GeoJSON-Prüfungen verwenden diese
kompaktere Sicht. [Vertrag und Abnahme](docs/compact-native-publication-records.md).
Schema 120 berechnet GeoJSON auf dem gehaltenen Batch-Datensatz und übergibt eine
gebundene Datei zur bisherigen Inhalts-/Provenienzprüfung. Die Geometrie wird nicht
mehr aus Python an Rust zurückgesendet. [Vertrag und Abnahme](docs/native-batch-geojson.md).
Schema 121 leitet die SVG-Kilometerabfragen im gehaltenen Rust-Modell ab und
vermeidet die vollständige Python-Modellkopie für diese Vorbereitung. Die
Python-Rekonstruktion bleibt bestehen. [Vertrag](docs/retained-native-svg-queries.md).
Schema 122 hält den vollständigen nativen SVG-Renderplan im Worker und bestätigt
die Datei mit Modellbindung, Abmessungen und SHA-256. Python prüft die SVG-Datei;
Compare behält die unabhängige vollständige Planprüfung. Die Python-Modell-
rekonstruktion bleibt vorerst nötig. [Vertrag](docs/compact-retained-svg-publication.md).
Schema 123 schreibt Veröffentlichungsmetadaten mit Originaltags und geordneter
QA-Provenienz auf dem noch gehaltenen nativen Batch-Datensatz. Python prüft eine
gebundene Datei statt Metadatenplan-RPC und Tag-Anbindung. Der vollständige
Modelltransfer bleibt bestehen. [Vertrag](docs/native-publication-metadata.md).
Schema 124 ersetzt den vollständigen Modelltransfer im vollständig vorbereiteten
nativen Veröffentlichungsweg durch Hauptlauf, Zähler und Diagnosefakten. Schema
125 erzeugt SVG-Objektzuordnungen in Rust; Schema 126 liest die Metadatendatei
direkt für River-JSON. Python rekonstruiert dort kein RiverModel mehr. Compare und
bisherige APIs bleiben erhalten. [Vertrag](docs/compact-native-model-publication.md).
Schema 127 verbindet PBF-Import, begrenzte Modellbatches und Gewässerdateien in
einem direkt aufrufbaren Rust-Auftrag. Der Plan kann mit dem nativen Einstieg
oder dem Python-Referenzhelfer vorbereitet werden. [Cache und Wiederaufnahme](docs/native-river-cache.md) laufen
im Rust-Auftrag. Die optionale [Gebietszuordnung](docs/native-river-areas.md)
ergänzt Hauptlauf- und Abzweigmetadaten vor der Checkpoint-Veröffentlichung;
der optionale [Wasserflächen-Snapshot](docs/native-river-waterbodies.md) ergänzt
verbundene stehende Gewässer mit Detaildaten und radialen SVGs. Die optionale
[globale Datenveröffentlichung](docs/native-global-publication.md) ergänzt einen
zusammenhängenden `site/`-Snapshot mit Manifest, Gesamtkatalog, Browserindex und
Kacheln. Die optionale [Website-Finalisierung](docs/native-website-finalization.md)
ergänzt versionierte Webressourcen, Objektindex, SEO-Seiten und Sitemaps im selben
Snapshot. Der regionale Standardaufruf verwendet nach der Betriebsabnahme Rust
als Standard; `--build-engine python` erhält den ausdrücklichen Referenz-/Fallbackpfad.
[Aufruf, Fehlervertrag und Abnahme](docs/native-river-build.md).
Der [installierbare native Einstieg](docs/native-runtime-profile.md) ergänzt
`--native-build` mit eingebetteten Regeln, Unicode, Layouts und CSS sowie
expliziten GEOS-/PROJ-Hostbindungen. Er unterstützt auch die Website-Ausgabe;
die [regionale Auswahl](docs/native-regional-selection.md) ergänzt automatische
Q-/R-/W-Ziele und eine optionale Bounding Box. Der
[Rust-Modus im regionalen CLI](docs/native-regional-cli.md) übernimmt Review-State
und automatische Threadwahl. Die [operativen Einstiegspunkte](docs/native-operational-build.md)
binden den Rust-Modus ausdrücklich über `BUILD_ENGINE=rust` an Make/Buildscript
und laden ausschließlich `OUTPUT/site/` hoch. Offizielle Catchments bleiben ein
separater Python-Nachlauf. Auch Make/Buildscript und Upload wählen ohne Engine-
Angabe Rust. Bestehende Python-Konfigurationen benötigen `BUILD_ENGINE=python`;
für Rust sind Binary und Laufzeitprofil ausdrücklich zu konfigurieren.
`scripts/build-regional-site.sh` bleibt
für bereits separat gerenderte Ausgabeordner erhalten.
Vor einer Fortsetzung immer den tatsächlichen Stand von `main` und offener Pull
Requests abrufen.

---

## 1. Ziel des Projekts

Das Werkzeug erzeugt aus OpenStreetMap-Daten einen schematischen, eindimensionalen **Flussfahrplan** als SVG.

Bevorzugte Eingabe ist eine Wikidata-ID; Standard-Testfall ist die Oder `Q445057`.

Grundidee:

```text
Overpass-Queries
       ↓
Download + optionaler Cache
       ↓
OSM-Rohdaten
       ↓
Graph / hydrologische Interpretation
       ↓
neutrales River-JSON
       ↓
SVG-Renderer
       ↓
Standalone-SVG
```

Das SVG ist die kanonische visuelle Ausgabe. Es soll ohne JavaScript, externe Daten oder andere Laufzeitabhängigkeiten geöffnet und weitergegeben werden können.

### Rahmenbedingung für die Kartenanwendung

Die Web-SVGs werden inline in einem DIV neben einem Kartenhintergrund verwendet. Klickt der Nutzer dort auf ein anderes Gewässer, steuert nicht das SVG selbst die Navigation. Die umgebende Webseite kann anhand der Gewässeridentität den vollständigen Verlauf auf der Karte zentrieren und hervorheben sowie das zugehörige Fahrplan-SVG im benachbarten DIV laden.

Darstellung, Identität und Navigation bleiben deshalb getrennt. Interaktive Gewässerobjekte tragen stabile Wikidata-Kennungen in `data-*`-Attributen; vorhandene OSM-Identitäten bleiben ebenfalls maschinenlesbar. Das SVG enthält weder Kartenbibliothek noch Kartenlogik oder vollständige Karten-Geometrien. `--waterway-link-mode direct` erzeugt relative `href`-Links auf `Q1234.svg`, `host` erzeugt datenbasierte Interaktionsziele ohne direkte Navigation und `none` schaltet Gewässerverlinkungen vollständig ab. `--embedded` blendet die sichtbare Überschrift aus und wählt ohne expliziten Linkmodus automatisch `host`. Das Wurzel-`<title>` bleibt in allen Modi erhalten.

Der bevorzugte Einbindungsweg ist inline in das DOM eingesetztes SVG. Bei `<img>` sind die internen Objekte für die Elternseite nicht interaktiv; `<object>` erfordert eine gesonderte Ereignisbehandlung. Issue [#26](https://github.com/bitnapper/Flussdiagram.me/issues/26) dokumentiert die Vorgabe und ihre Abnahmekriterien.

## 2. Zentrale fachliche Prinzipien

### OSM-Daten nicht heimlich korrigieren

OSM ist die maßgebliche Quelldatenbasis. Fehlerhafte OSM-Daten sollen sich möglichst in der Darstellung bemerkbar machen, damit sie in OSM korrigiert werden können.

Insbesondere wird die Node-Reihenfolge von `waterway`-Ways bewusst als Fließrichtung interpretiert:

- endet ein angeschlossener Way am Hauptlauf → `tributary` / Zufluss;
- beginnt er am Hauptlauf → `distributary` / Abfluss;
- bildet die gerichtete Nicht-Hauptlauf-Topologie einen Weg von einer Ausleitung zu mindestens einer Wiedereinleitung → `side_stream` / Seitennetz.

Eine falsch herum gemappte OSM-Way-Richtung soll **nicht** automatisch durch eine Plausibilitätsheuristik versteckt werden.

### Entfernungen

Kilometerangaben werden entlang des Gewässergraphen ab der Mündung berechnet, nicht als Luftlinie.

- Mündung = `0 km`
- Entfernung steigt flussaufwärts
- Hauptlauf wird schematisch vertikal dargestellt
- Quelle oben, Mündung unten

### Topologie vor Geometrie

Gemeinsame OSM-Nodes sind für echte hydrologische Verbindungen maßgeblich. Eine bloße geometrische Nähe darf nicht als Verbindung behandelt werden. Geladene, als Brücke oder Aquädukt getaggte Ways können den Hauptlauf dagegen als rein visuelle Ereignisse geometrisch kreuzen, ohne Teil des Gewässergraphen zu werden.

---

## 3. Aktueller CLI-Stand

Wichtige Optionen:

```text
--cache-dir
--no-cache
--refresh-cache
--osm-input (Alias: --input-json)
--osm-output (Alias: --save-osm-json)
--river-json-input
--river-json-output (Alias: --json-output)
--svg-output
--quiet
--debug
--embedded
--waterway-link-mode {direct,host,none}
--show-unnamed-tributaries
--show-fish-passes
--legend
--layout-preset {compact,wide,metro}
--stylesheet DATEI.css
--stylesheet-reference PFAD_ODER_URL
```

Besonders wichtig für den OSM-QA-Workflow:

```bash
flussdiagramme Q445057 --refresh-cache --debug
```

`--refresh-cache` ignoriert vorhandene Query-Caches und fragt Overpass neu ab. Das ist ausdrücklich erwünscht, um nach OSM-Korrekturen einen neuen Datenstand zu prüfen.

Der Cache enthält rohe Overpass-Antworten; Änderungen an einer Query führen durch den Query-Hash zu einem neuen Cache-Eintrag.

---

## 4. Aktuell beschlossene SVG-Darstellung

### Hauptlauf

- senkrechte blaue Linie;
- Quelle oben, Mündung unten;
- Überschrift standardmäßig **mittig über der Quelle/Hauptachse**;
- derzeit Fließrichtungs-Chevrons auf dem Hauptlauf;
- die Hauptlauf-Chevrons müssen rein per CSS leicht abschaltbar bleiben.

Aktuell ist dafür eine eigene Klasse vorhanden:

```css
.flow-indicator-main-stem { display: none; }
```

Damit kann nur die Fließtextur des Hauptlaufs abgeschaltet werden, ohne Zu-/Abflüsse zu verändern.

### Fließrichtungs-Chevrons

Die Fließrichtung soll optisch und nicht durch Wörter wie „Zufluss“ oder „Abfluss“ erkennbar sein.

Aktueller Designwunsch:

- die ursprüngliche Linienbreite des jeweiligen Gewässers bleibt erhalten;
- zwei im CSS einstellbare Farben wechseln sich als durchgehende Chevronbänder ab;
- beide Farbanteile füllen die komplette Linienbreite, ohne zusätzliche Randlinie;
- die Breite beider Farbabschnitte wird über `stroke-dasharray` im CSS eingestellt;
- keine zusätzlichen Pfeilspitzen am Ende der Linien;

Richtung im Schema:

- Hauptlauf: von der Quelle nach unten zur Mündung;
- Zufluss links: nach rechts **zum** Hauptlauf;
- Zufluss rechts: nach links **zum** Hauptlauf;
- Abfluss links: nach links **vom** Hauptlauf weg;
- Abfluss rechts: nach rechts **vom** Hauptlauf weg;
- lineares Mündungsgewässer: entsprechend seiner aus OSM bestimmten Fließrichtung.

Die aktuelle zweifarbige Chevron-Version wurde sowohl mit synthetischen Testflüssen als auch mit den bereitgestellten echten Oder-Daten gerendert und visuell geprüft.

### Zu- und Abflüsse

- einfache Äste derzeit waagerecht;
- Lage links/rechts wird soweit möglich aus der lokalen OSM-Geometrie bestimmt;
- sichtbare Labels enthalten **nicht** die Wörter „Zufluss“ oder „Abfluss“;
- bei benannten Ästen: Name + Kilometerangabe;
- `waterway=*` ist kein Ersatzname;
- unbenannte Zuflüsse werden im SVG standardmäßig **nicht** gerendert;
- `--show-unnamed-tributaries` blendet sie ein;
- die Äste bleiben unabhängig von der SVG-Sichtbarkeit im River-JSON erhalten.

Die Option betrifft derzeit ausdrücklich `tributary`; unbenannte Abflüsse sind damit nicht pauschal ausgeblendet.

#### Bewusster Umfang eines Zuflusses

Für den Flussfahrplan ist nur das Gewässer relevant, das unmittelbar in den dargestellten Hauptfluss einmündet. Es wird als einzelner schematischer Anschluss am korrekten Flusskilometer dargestellt. Seine eigenen Zuflüsse, sein Einzugsgebiet und weitere Untergewässer sollen **nicht** rekursiv geladen, modelliert oder gerendert werden. Ein „vollständiges Unter-Flusssystem“ eines Zuflusses ist daher kein offener Projektpunkt.

Mehrere OSM-Ways sind bei einem normalen Zufluss nur dann von Interesse, wenn sie gemeinsam dasselbe einmündende Gewässer repräsentieren und ausschließlich zur Ermittlung seiner Identität benötigt werden. Für ein namenloses direktes Mündungssegment wird deshalb eine bereits geladene passende `type=waterway`-Relation berücksichtigt: `name=*` am Way hat Vorrang, andernfalls liefert `name=*` der Relation das Label. Dafür wird keine weitere Geometrie geladen. Eigene Nebenflüsse des Zuflusses dürfen dadurch nicht in das Modell gelangen.

`RiverBranch.name_source` hält `way` oder `relation` fest. Wurde der Name nur von der Relation übernommen, enthält `qa_flags` den Wert `name_from_relation_missing_way_name`. Das Debug-SVG zeigt Way und Relation weiterhin als getrennte OSM-Links, enthält aber bewusst keinen zusätzlichen QA-Text. Stattdessen gibt die Pipeline einmal pro betroffenem Ast einen Konsolenhinweis mit Asttyp, Name, Way-ID und Relations-ID aus. `--quiet` unterdrückt ihn zusammen mit den übrigen Statusmeldungen. Der Hinweis fordert zur Prüfung auf, behauptet aber nicht automatisch einen OSM-Fehler, weil die zentrale Namenspflege auf einer Wasserweg-Relation zulässig sein kann.

### Seitenarme

`side_stream` wird als gerichtetes Seitennetz modelliert. `side_networks.py` baut aus den Nicht-Hauptlauf-Ways einen `nx.DiGraph` in OSM-Node-Reihenfolge; `hydrology.py` übernimmt nur das Ergebnis in das Flussmodell:

- Hauptlauf → Nicht-Hauptlauf = `outlet` / Ausleitung;
- Nicht-Hauptlauf → Hauptlauf = `inlet` / Wiedereinleitung;
- nur ein gerichteter Pfad von `outlet` zu `inlet` bildet ein Seitennetz;
- gerichtete Pfade mit gemeinsamen Nodes werden zu einem Netz gruppiert;
- ein Netz darf mehrere `outlet`- und `inlet`-Ports besitzen.

Diese Richtungsbedingung ist zwingend. In den Oder-Testdaten existiert ein ungerichteter Weg von der oberen Oder über Clausthaler Flutgraben, Sonnenkappe und Rotenbeek durch die Sieber zu deren Odermündung. Die verbindenden Gräben laufen jedoch entgegengesetzt zum Sieber-Abschnitt. Die alte ungerichtete Erkennung erzeugte daraus fälschlich „Sieber — 10,9–51,0 km“; die gerichtete Erkennung lässt die Sieber korrekt als einfachen Zufluss bei 10,9 km stehen.

Die Identität wird vom Ausleitungs-Way bestimmt: passende Wasserweg-Relation vor `wikidata=*` vor `name=*`. Ein anders benanntes, in gleicher Richtung liegendes Endstück ist erlaubt. Beim Mühlengraben `Q137864357` führt der gerichtete Kernpfad über zehn Mühlengraben-Ways und den ab der Einmündung gemeinsam genutzten unteren Teil eines Beber-Ways zurück zur Oder. Die Relation des Auslasses liefert trotzdem den Namen Mühlengraben.

Mehrteilige anonyme Pfade ohne Relation, Wikidata-ID oder Name am Auslass werden nicht zu einem großen Netz zusammengezogen. Ein-Way-Seitenarme bleiben möglich. Im River-JSON stehen `way_ids`, `relation_id`, `path_node_ids`, `path_length_km` und zusätzlich `connections` mit `node_id`, `km` und `role`.

Darstellung:

- die äußeren Ports und der Parallelverlauf bilden einen einzigen U-förmigen Pfad mit runden Ecken;
- weitere Ports stoßen mit runder Linienkappe an den Parallelpfad;
- genau zwei Anschlüsse mit weniger als 48 SVG-Einheiten Abstand verwenden die kurze Ausladung des Presets (`.branch-side-stream-short`);
- sonst gilt die normale Ausladung (`.branch-side-stream-long`, `.branch-side-network`);
- jeder Port erhält Chevrons gemäß `outlet`/`inlet`; der Parallelverlauf folgt dem repräsentativen gerichteten Kernpfad;
- alle Anschlusskoordinaten bleiben exakt auf ihren Flusskilometern.

Ein-Way-Seitenarme erhalten ebenfalls zwei gerichtete `connections`, abgeleitet aus erstem und letztem Hauptlaufkontakt in OSM-Way-Reihenfolge. Damit besitzen auch die kurzen Fälle eine ausdrückliche Fließrichtung im River-JSON und SVG.

### SVG-Ebenen und horizontale Presets

Die Zeichenreihenfolge ist explizit:

1. `#branch-layer`: Mündungsgewässer, Zu-/Abflüsse und Seitennetze;
2. `#main-stem-layer`: Hauptlauf und Hauptlauf-Chevrons;
3. `#event-layer`: Quelle, Mündung, Wehre und alle übrigen Wegmarken.

Nebenlinien enden damit optisch unter dem Hauptlauf und können dessen Muster nicht überdecken. Wegmarken bleiben vollständig auf der Hauptachse sichtbar.

`SVG_LAYOUT_PRESETS` in `svg_renderer.py` ist die zentrale Konfiguration. `compact` ist Standard mit 800 Einheiten Dokumentbreite, mittiger Hauptachse bei x=400, 75 Einheiten normaler Astlänge und 35 Einheiten kurzer Seitennetz-Ausladung. `wide` verwendet 1500/750/150/70 und besitzt damit ebenfalls eine mittige Hauptachse. `--layout-preset` wählt das Preset; die vertikale Kilometerpositionierung bleibt davon unabhängig.

Erkannte innere Parallelpfade, Zuflüsse und Ereignisse innerhalb eines Seitennetzes werden dargestellt. Pro Portpaar wird der kürzeste gerichtete Kernpfad verwendet. Gleichwertige Hauptarme und Deltas bleiben zurückgestellt. Das optionale Metro-Layout ist in [docs/metro-layout.md](docs/metro-layout.md) beschrieben. Siehe auch `SONDERFAELLE.md`.

### Mündung

Die gewünschte vertikale Reihenfolge ist:

```text
Mündungssymbol
0.0 km
Name des Mündungsgewässers
```

- `0.0 km` im selben normalen Labelstil wie andere Kilometerangaben;
- Name des aufnehmenden Gewässers mittig darunter;
- keine Überlagerung mit dem eingezeichneten Mündungsgewässer.

Im Debug-Modus steht neben `0.0 km` ein Info-Symbol. Die Mündungs-Node und das aufnehmende OSM-Objekt erscheinen erst in der anklickbaren Infobox und beanspruchen keinen zusätzlichen Platz unter der Mündung.

Bei einem linearen aufnehmenden Gewässer wird dessen Fließrichtung dargestellt. Die OSM-Way-Richtung wird dafür auch zur Bestimmung der orografischen Einmündungsseite benutzt.

Bei See, Teich, Reservoir, sonstiger Wasserfläche oder Meer wird keine Fließrichtung erfunden; diese werden als richtungslose Gewässerfläche behandelt.

### Quelle und Mündung

SVG-Tooltip/Titel heißen schlicht:

- `Quelle`
- `Mündung`

Nicht wieder „Quelle / oberes Ende“ verwenden.

### Ereignisse / Wegpunkte

Bekannte semantische Typen umfassen u. a.:

- Wehr
- Damm
- Furt
- Wasserfall
- Stromschnellen
- Schleusen-/Schütz-/Fluttor
- Fischpass
- Quelle
- benannter Punkt

Die Art des Objekts soll primär über Symbol und CSS-Klasse erkennbar sein. Bei Wehr/Furt usw. soll nicht unnötig der Typ als Text vor einen Eigennamen geschrieben werden.

Die frühere generische Beschriftung **„Verzweigung“** aufgrund von Graphgrad > 2 ist entfernt und soll nicht wieder eingeführt werden; sie hatte keine eindeutige hydrologische Bedeutung.

Fischpässe (`waterway=fish_pass`) bleiben als durchströmte Wege Bestandteil des neutralen River-Modells, sind im SVG aber unabhängig von ihrem Namen standardmäßig ausgeblendet. `--show-fish-passes` aktiviert sie mit `.branch-fish-pass`, `.branch-object-fish-pass` und einem kleinen Vektorfisch. Auch punktförmige Fischpass-Ereignisse werden erst mit dieser Option sichtbar. `--show-unnamed-tributaries` hat darauf keinen Einfluss.

Der Graph verwendet eine Positivliste tatsächlicher Fließgewässer. `waterway=flowline` zählt als reguläre hydrologische Verbindung, insbesondere durch Seen und Stauseen. `waterway=pressurised` wird dagegen nur aufgenommen, wenn der Way bereits über die Ziel-Wikidata-ID oder die Hauptflussrelation als Teil des Zielgewässers bestimmt ist; beliebige angeschlossene Druckleitungen werden damit nicht zu normalen Nebenästen. Referenzfall ist die Oder in der Odertalsperre: Die Hauptrelations-Ways `282387085`, `1299443559`, `310689869` und `310685316` bilden eine durchgängige Folge aus `flowline` und `pressurised`. Dadurch werden `waterway=dam`, `waterway=weir` und `waterway=rapids` weiterhin nicht als Zu- oder Abflüsse interpretiert. Damm- und Wehr-Ways werden stattdessen anhand gemeinsamer Nodes auf den Hauptpfad projiziert und zu genau einem Ereignis reduziert. Mehrere Treffer ergeben zunächst den Mittelpunkt des betroffenen Kilometerintervalls. Teilt ein Damm jedoch einen Treffernode mit dem unteren Rand eines durchflossenen Gewässers, wird er exakt auf diese Abschnittsgrenze gesetzt. River-JSON und Debug-Infobox bewahren Objekttyp, OSM-ID, Match-Methode, Treffernodes, Kilometerintervall und die Identität des begrenzten Gewässers. Referenzfälle sind die Vorstaumauer der Oker, Way `26199693`, sowie die abschließende Okertalsperre, Way `24866840`, am unteren Rand des Okerstausees, Way `4933680`.

### Durchflossene Abschnitte

Geschlossene Wasser-Ways und Wasser-Multipolygone werden bei mindestens zwei gemeinsamen Hauptpfad-Nodes oder mindestens zwei innerhalb ihrer vollständig geladenen Fläche liegenden Hauptpfad-Nodes als `RiverPassage` mit Eintritts- und Austrittskilometer modelliert. Innere Multipolygonringe werden von der Flächenprüfung ausgenommen. Dasselbe Modell gilt für lineare `waterway=rapids`-Ways, die weiterhin gemeinsame Nodes benötigen. Flussbetten mit `water=river` oder `waterway=riverbank` sind ausgeschlossen. Multipolygon-Relationen unterdrücken doppelte Darstellungen ihrer Mitglieds-Ways. Das SVG zeichnet diese Abschnitte als abgerundete Flächen in einer eigenen Ebene hinter Ästen und Hauptlauf; vollständig enthaltene Abschnitte werden schmaler verschachtelt. Referenzfälle sind der Okerstausee, Way `4933680`, sowie Ausgleichsbecken Odertalsperre, Odertalsperre und Oderteich.

Ein Damm-Way ohne gemeinsamen Hauptlauf-Node kann über gemeinsame Nodes mit dem Rand einer erkannten Passage zugeordnet werden. Der Vergleich seiner Entfernung zum unteren und oberen Passageanker bestimmt die nähere Grenze; dort wird er als einzelnes Ereignis positioniert. River-JSON und Debug-Infobox kennzeichnen diese Zuordnung als `waterbody_boundary` und bewahren die Identität der begrenzten Wasserfläche. Eine weitergehende geometrische Projektion für andere korrekt kreuzende oder überlagernde Objekte ohne gemeinsamen Node bleibt Zukunftsarbeit und darf keine hydrologischen Graphkanten erzeugen.

### Labels

- sichtbare Labels möglichst einzeilig;
- normales Schriftgewicht;
- Text darf keinen `stroke` von Symbolklassen erben;
- Objektgruppen und eigentliche Symbolklassen müssen deshalb getrennt bleiben.
- Ast-, Passage- und Ereignislabels werden vor dem Rendern gemeinsam gesammelt, je Darstellungsseite sortiert und auf mindestens 18 SVG-Einheiten Abstand verteilt;
- Astseiten stammen weiterhin aus der lokalen Gewässergeometrie; Passage- und Ereignislabels wählen anhand aller bereits belegten Labelpositionen die lokal weniger belastete Seite;
- das Ereignissymbol beziehungsweise der Anschluss bleibt am metrisch korrekten `y(km)`;
- verschobene Labels erhalten eine Führungslinie mit `.label-leader`;
- Ereignissymbole selbst werden nicht verschoben und können bei fast identischen Kilometern weiterhin überlappen;

### Vertikale Punktverteilung

Der Standardmodus ist `uniform`: Alle unterschiedlichen sichtbaren Hauptlaufpositionen werden nach Flusskilometer sortiert und mit gleichen vertikalen Schritten gezeichnet. Als Positionen zählen Endpunkte, Ereignisse, normale Astanschlüsse sowie sämtliche Seitennetz-Ports. Mehrere Objekte am exakt selben Kilometer teilen weiterhin einen Anker; ausgeblendete unbenannte Zuflüsse beeinflussen die Geometrie nicht. Die Kilometerwerte bleiben reale Distanzen entlang des Hauptlaufgraphen und werden nur von der visuellen Abstandsberechnung entkoppelt.

Mit `--vertical-scale proportional` bleibt die bisherige lineare Formel `y(km)` verfügbar. Der gewählte Modus erscheint am SVG-Wurzelelement als `data-vertical-scale`. Horizontale Presets bleiben davon unabhängig. Die Einstufung eines physisch kurzen Seitennetzes wird weiterhin aus seinem Kilometerabstand in der proportionalen Referenzgeometrie abgeleitet, damit der Wechsel zu `uniform` nicht versehentlich dessen kompakte horizontale Ausladung entfernt.
- echte Textbreiten werden noch nicht gemessen.

### Legende

Die Legende ist **standardmäßig aus** und wird nur mit

```bash
--legend
```

gerendert.

Die vom Nutzer positiv bewertete Designrichtung ist eine kompakte, klar gegliederte Legende wie in der visuellen Skizze aus der Entwicklungssitzung. Die aktuelle Implementierung ist funktional, aber diese Gestaltung ist noch nicht als endgültig abgenommen.

Legenden-Symbole sollen möglichst dieselben semantischen CSS-Klassen wie die eigentlichen Kartenobjekte verwenden.

---

## 5. Debug-Modus als OSM-QA-Werkzeug

`--debug` dient dem direkten Abgleich mit OSM. Normale Labels enthalten dabei nur ein kleines `ⓘ`. Es öffnet über einen SVG-Anker und CSS `:target` eine Infobox oberhalb des Diagramms; `×` oder ein Klick auf den abgedunkelten Hintergrund schließt sie. Dafür wird kein JavaScript verwendet.

Angezeigt werden je nach Objekt u. a.:

- OSM Node ID
- OSM Way ID
- bei Seitennetzen alle Ausleitungs- und Wiedereinleitungs-Nodes samt Rolle
- Rohinformationen wie `waterway=*` und `ref=*`

**Nur das Info-Symbol und der eigentliche OSM-ID-Text innerhalb der Infobox sollen klickbar sein.** Namen, Kilometerangaben, Symbole und komplette Labels dürfen nicht pauschal zu OSM verlinkt werden.

Zielworkflow:

```text
auffällige Darstellung
→ Debug-ID anklicken
→ OSM prüfen/korrigieren
→ --refresh-cache
→ erneut rendern
```

---

## 6. Aktuelle Hydrologie- und Datenmodellierung

### RiverModel

Das neutrale Modell enthält derzeit im Wesentlichen:

- Wikidata-ID und Name
- Mouth/Source Node ID
- Hauptlauflänge
- `main_path`
- Ereignisse
- Nebenäste (`RiverBranch`)
- optionales `mouth_receiver`
- Metadaten

`metadata.osm_objects` bewahrt für alle in der öffentlichen Flussansicht
referenzierten Nodes, Ways und Relationen die exakten OSM-Tags sowie ihre Rollen
im Modell (`main`, `event`, `branch`, `passage`, `source_branch`,
`source_waterbody` oder `mouth_receiver`). Die statische Webansicht nutzt diese
Daten, um Namens-Tags mit dem jeweiligen OSM-Ursprungsobjekt zu zeigen. Ältere
River-JSON-Dateien ohne diese optionale Sammlung bleiben darstellbar.

Die Webansicht lädt Wikidata-Metadaten erst beim Öffnen eines Gewässers direkt
von der Wikibase-API. Laufende und abgeschlossene Anfragen werden pro QID für die
Browser-Sitzung wiederverwendet; Fehler bleiben auf den Metadatenbereich
beschränkt und können erneut versucht werden. Die Sprachreihenfolge folgt den
Browsersprachen und enthält zusätzlich immer Deutsch und Englisch. Der
Namensabgleich unterscheidet nur sichere Gleichheit, einfache typografische
Varianten sowie einseitig vorhandene Namen; eine unscharfe Ähnlichkeitssuche ist
bewusst ausgeschlossen.

Der Faktenabgleich ergänzt die bestehende Ansicht um Wikidata-Länge (`P2043`),
Quelle (`P885`) und Mündung (`P403`). Verknüpfte Quell- und Mündungsobjekte
werden in einer zweiten, auf höchstens 50 IDs begrenzten Wikibase-Anfrage
beschriftet; schlägt nur diese Beschriftung fehl, bleiben die QID-Links nutzbar.
Längen in Metern oder Kilometern werden auf Kilometer vereinheitlicht und mit
der berechneten OSM-Hauptlauflänge verglichen. Bis einschließlich fünf Prozent
Unterschied gilt die Anzeige als nah beieinander; größere Unterschiede werden
neutral als Abweichung markiert und verändern das Modell nicht. Quell- und
Mündungswerte werden nur über vorhandene Wikidata-IDs verglichen, nie über
Namensähnlichkeit.

Zusätzlich zeigt die Metadatenansicht die LAWA-Gewässerkennzahl aus `P3866` und
höchstens das erste best-rank Bild aus `P18`. Die größenbegrenzte Bildvorschau
wird erst nach Auswahl eines Gewässers von Wikimedia Commons geladen, verwendet
Lazy Loading und übermittelt keinen Referrer. Dateiname und Commons-Dateiseite
bleiben als Herkunft sichtbar; ein Ladefehler entfernt nur die defekte
Vorschau. Die Datenschutzerklärung nennt Commons und den Wikimedia-Medienserver
als zusätzliche externe Bildziele.

`RiverBranch` besitzt weiterhin `way_id` als stabile repräsentative ID für vorhandene SVG-IDs. Zusätzlich enthält es:

- `way_ids`: alle Ways des tatsächlich verwendeten Pfads;
- `relation_id`: die passendste Wasserweg-Relation des Ausleitungs-Ways, falls vorhanden;
- `path_node_ids`: Node-Folge des erkannten Pfads;
- `path_length_km`: Länge dieses Pfads, soweit graphweit ermittelt.
- `connections`: alle Hauptlaufports mit `node_id`, `km` und `role = outlet|inlet`.
- `name_source`: Herkunft des sichtbaren Namens (`way` oder `relation`);
- `qa_flags`: maschinenlesbare Prüfhinweise, derzeit insbesondere `name_from_relation_missing_way_name` und `junction_in_way_interior`.

### Konsolen-QA

`qa.collect_osm_qa_findings()` erzeugt ausschließlich Konsolenhinweise für hochgradig belastbare Topologieauffälligkeiten: mehrere Relationen mit der Wikidata-ID des Hauptflusses, fehlende oder doppelte Way-Mitglieder der Hauptrelation, fehlende Nodes in Hauptlauf-Ways, mehrere unverbundene Hauptlaufkomponenten sowie einzelne umgekehrt oder innerhalb desselben Ways gemischt gerichtete Segmente des erkannten Hauptpfads. `unsupported_main_waterway_type` weist auf ein als Hauptlauf identifiziertes Way hin, dessen `waterway=*`-Wert nicht als hydrologische Linie unterstützt wird und das den Hauptpfad daher vorzeitig abschneiden kann. Zusätzlich meldet die Pipeline `junction_in_way_interior`, wenn ein Neben-Way den Hauptlauf nur an einem inneren Way-Node berührt und die Klassifikation als Zu- oder Abfluss deshalb auf einer Heuristik beruht. Die Meldungen verändern weder Modell noch SVG und werden mit `--quiet` unterdrückt.

`named_waterway_without_wikidata` ist bewusst kein Fehlerurteil, sondern eine Kandidatenliste für Wikidata-Arbeit. Geprüft werden benannte Gewässer, die als Zu- oder Abfluss, Seitenkanal, Quellfluss, durchflossenes Gewässer oder Quell-/Mündungsgewässer in das Modell gelangt sind. Für eine Wasserweg-Relation zählen ihre eigenen Tags und die Tags aller geladenen Way-Mitglieder gemeinsam; sobald irgendwo `wikidata=*` vorhanden ist, entfällt der Hinweis. Unvollständig geladene Relationen und Fischpässe werden nicht gemeldet. Reale Referenz ist der Schmidtstalbach, OSM-Relation `19145558`.

Bewusste Grenze: Ist die gesamte Hauptrelation konsistent, aber vollständig gegen die reale Fließrichtung gemappt, kann dies ohne unabhängigen Mündungsbeleg nicht aus derselben Way-Richtung erkannt werden. Namensabweichungen, fehlende Namen, ungewöhnliche Längen und komplexe Verzweigungen werden ebenfalls nicht pauschal als Fehler gemeldet, da sie zulässige Modellierung oder reale Hydrologie darstellen können.

### MouthReceiver

Aktuell gespeichert werden:

- `object_type` (`way` oder `relation`)
- OSM-ID
- Name
- Art des Gewässers
- bei linearen Gewässern ggf. `bank = left|right`
- `wikidata_id`, direkt vom Objekt oder aus seiner Wasserweg-Relation

### Mündungsgewässer

Lineare `waterway=*`-Objekte werden bevorzugt, wenn sie vom Mündungsnode in OSM-Fließrichtung weiterlaufen. Wasserflächen bzw. Küstenlinien werden als richtungslose Empfänger berücksichtigt. Wasserrelationen werden als Fallback betrachtet.

---

## 7. Overpass-Aufteilung

Die Abfragen liegen bewusst separat unter
`src/flussdiagramme/resources/queries/`, derzeit insbesondere:

```text
main_river.overpass
connected_waterways.overpass
side_stream_relations.overpass
features.overpass
```

`connected_waterways.overpass` holt derzeit neben verbundenen `waterway`-Ways auch berührende Wasserflächen, `water=*`, `natural=water`, `natural=coastline` und zugehörige Wasserrelationen, damit ein Mündungsgewässer als Fluss oder Fläche erkannt werden kann. `features.overpass` lädt zusätzlich Ways für Dämme, Wehre, Stromschnellen und Wasserflächen an Hauptlauf-Nodes sowie deren Wasser-Multipolygone und vollständige Mitgliedsgeometrie. Über `is_in` werden außerdem Wasserflächen ermittelt, die Hauptlauf-Nodes räumlich enthalten, ohne Rand-Nodes mit dem Hauptlauf zu teilen; anschließend werden Damm- und Wehr-Ways an deren geladenen Grenzen ergänzt. Brücken-Ways im Umkreis von 20 Metern um die Hauptlauf-Ways werden ebenfalls geladen. Der Regional-PBF-Build bewahrt `bridge=*`-Ways und übernimmt pro Fluss nur Kandidaten, deren Geometrie-Boundingbox einen Hauptlauf-Way schneidet. `crossings.py` prüft ihre Segmente anschließend auf echte geometrische Schnitte ohne gemeinsamen OSM-Node und projiziert erkannte Straßen-/Bahnbrücken und Aquädukte als Ereignisse auf den Flusskilometer, ohne eine Graphverbindung zu erzeugen.

Für mehrteilige lineare Gewässer werden zunächst zwei begrenzte Way-Nachbarschaftsstufen ab den direkt am Hauptlauf liegenden Waterways geladen. `connected_waterways.overpass` gibt berührende Wasserweg-Relationen nur als Relationskörper mit Tags und Mitglieds-IDs aus; es expandiert nicht mehr sämtliche Relationen vollständig.

Nach diesen drei Standardabfragen bestimmt `pipeline.side_stream_relation_ids()` anhand der Way-Richtung, welche direkt berührenden Ways tatsächlich vom Hauptlauf wegführen. Nur Wasserweg-Relationen, die einen solchen Ausleitungs-Way enthalten, werden anschließend durch `side_stream_relations.overpass` vollständig mit Mitglieds-Ways und Nodes nachgeladen. In den bereitgestellten Oder-Daten sinkt der reproduzierte Bestand dadurch von 841 auf 163 Ways und von 47 vollständig expandierten auf 7 gezielt ausgewählte Ausleitungsrelationen. `--refresh-cache` ist nach dieser Query-Änderung erforderlich; durch den Query-Hash entstehen automatisch neue Cache-Dateien.

---

## 8. Bekannte Grenzen und technische Schulden

Diese Punkte nicht mit „funktioniert bereits“ verwechseln:

### Mündungsunterdrückung ist noch zu breit

In `build_river_model()` werden derzeit alle einzelnen angeschlossenen Wasserwege am exakt gleichen Mündungsnode unterdrückt:

```python
if junction == mouth and rejoin is None:
    ...
    continue
```

Das kann einen echten zusätzlichen Zufluss ausblenden, der zufällig genau an der Mündung einmündet. Besser wäre später, nur das tatsächlich identifizierte Mündungsgewässer bzw. eindeutig zugehörige Segmente zu unterdrücken.

### Mündungsgewässer kann segmentiert sein

Ein aufnehmender Fluss kann an der Mündung in mehrere Ways aufgeteilt sein. Name und Relation können auf einem anderen Segment liegen. Das aktuelle Modell gruppiert diese Segmente noch nicht zu einem vollständigen Mündungsgewässer-Teilgraphen.

### Meer / Küstenlinie

`natural=coastline` kann als `sea` erkannt werden, liefert aber nicht automatisch den Namen des Meeres. Für Namen wie „Ostsee“ wäre ggf. zusätzlicher räumlicher Kontext nötig.

### Seitenarme / verzweigte Hauptläufe

- `main_path` ist aktuell eine einzelne Node-Liste;
- echte gleichwertige Hauptarm-Aufspaltungen brauchen später eher einen DAG/Korridor als einen einzelnen Pfad;
- Seitennetze werden als gerichtete Ausleitungs-/Wiedereinleitungspfade erkannt und können mehrere Hauptlaufports besitzen;
- bei mehreren Routen pro Portpaar wird nur der nach `length_m` kürzeste Pfad verwendet;
- überlappende Pfade werden zwar als ein Netz gruppiert, ihre innere Verzweigungsgeometrie wird im SVG noch nicht gezeigt;
- verschachtelte Seitenarme, Ereignisse auf Seitenarmen und Zuflüsse, die nur in das Seitennetz münden, fehlen;
- lange unrelationierte Way-Ketten außerhalb der zwei abgefragten Nachbarschaftsstufen können unvollständig bleiben;
- `metadata.unresolved_side_stream_components` bleibt vorerst aus JSON-Kompatibilitätsgründen vorhanden, wird von der gerichteten Erkennung aber aktuell leer ausgegeben.

### Mündungs- und Hauptlaufbestimmung

Die Wahl von Mündung und Hauptpfad ist weiterhin heuristisch. Braided rivers, Schleifen, Deltas und unvollständige OSM-Relationen können problematisch sein. Ein späterer manueller Override ist sinnvoll.

### Kreuzungen ohne gemeinsamen OSM-Node

Für geladene Ways mit `bridge=*` ist die geometrische Schnitt- und
Projektionslogik implementiert. Straßen- und Bahnbrücken sowie als Wasserweg
erkennbare Aquädukte erscheinen als Ereignisse, ohne eine hydrologische
Graphverbindung zu erzeugen. Wasserwegabschnitte mit `tunnel=culvert` werden
bewusst weder als Kreuzungsereignis noch als unterirdischer Verlauf dargestellt.
Noch nicht abgedeckt sind insbesondere ungetaggte Querungen und Pipelines.

### Label-Kollisionen

Die Kollisionsvermeidung sammelt einzeilige Ast-, Passage- und Ereignislabels in einem globalen Durchlauf. Astlabels behalten ihre aus der Gewässergeometrie abgeleitete Seite; Passage- und Ereignislabels wählen die lokal weniger belastete Seite. Anschließend werden alle Labels getrennt für links und rechts gemeinsam verteilt, halten mindestens 18 SVG-Einheiten Abstand und erhalten bei Verschiebungen Führungslinien. Die Logik berücksichtigt noch keine gemessenen Textbreiten oder überlappende Ereignissymbole. Lange Debug-Texte beeinflussen das Layout nicht, da sie nur in anklickbaren Infoboxen erscheinen.

### Quellen und Quellgebiete

Das neutrale Modell hält unter `source` eine eigenständige, von der Webansicht
unabhängige Quellenbeschreibung. `kind` unterscheidet `point`, `named_source`,
`spring`, `confluence` und `source_area`; OSM-Objekttyp, ID, Name, Wikidata-ID
und ein genauerer `subtype` bleiben dabei erhalten. Ein ungetaggtes oberes Ende
ist lediglich ein Quellpunkt. Ein Name macht daraus einen benannten Quellpunkt,
`natural=spring` eine explizit gemappte Quelle. Der Zusammenfluss gleichrangiger
Quellflüsse wird weiterhin durch `source_branches` belegt.

Ein Quellgebiet wird niemals über räumliche Nähe geraten. Eine Wasser- oder
Feuchtgebietsfläche muss den obersten Node des Hauptpfads auf ihrer Grenze
führen oder ihn geometrisch enthalten. So kann beispielsweise ein explizit
angeschlossenes `natural=wetland` + `wetland=bog` als Moor erscheinen, während
ein bloß benachbartes Moor unberücksichtigt bleibt.

Neben dem Mündungsgewässer kann das Modell unter `source_waterbody` nun eine Wasserfläche am Quellknoten führen. Die Erkennung ist rein topologisch: Der oberste Node des Hauptpfads muss unmittelbar zu einem geschlossenen Way oder einer Multipolygon-Relation mit `natural=water` beziehungsweise `water=*` gehören. Flussflächen mit `water=river` und dem älteren `waterway=riverbank`, lineare Wasserwege sowie Dämme sind absichtlich ausgeschlossen, damit weder das Flussbett des Hauptlaufs noch ein vermeintlicher Quellfluss als Quellgewässer erscheint. Bei Multipolygonen wird die Relation als Identität verwendet und ihr Mitglieds-Way nicht zusätzlich als Kandidat gezählt.

Das SVG zeichnet das Quellgewässer in der hinteren Gewässerebene als nach oben offene untere Ovalhälfte. Ihr tiefster Punkt liegt exakt am Quellnode; der Hauptlauf beginnt dort und reicht nicht in die Gewässerfläche hinein. Die optionale Legende verwendet dieselbe U-förmige Kontur. Der Quellmarker liegt zuletzt über beiden Ebenen, und seine Infobox verlinkt das OSM-Objekt. Mehrdeutige oder unbenannte Kandidaten erzeugen ausschließlich Konsolen-QA-Hinweise. Der Rehberger Graben ist der reale Referenzfall: Sein Quellnode `6419404663` liegt auf dem Oderteich-Way `896062955`.

### Entstehung aus gleichrangigen Quellflüssen

Wenn am oberen Hauptlauf-Endpunkt keine geeignete Wasserfläche liegt, kann das Modell stattdessen eine Entstehung aus Quellflüssen erkennen. Voraussetzungen sind mindestens zwei gerichtete Zuflüsse, die genau an diesem Node enden, eigenständige Namen tragen und verschiedene Gewässeridentitäten bilden. Way-Fragmente werden bevorzugt über eine Wasserweg-Relation, sonst über den normalisierten Namen gruppiert. Die normale Astliste wird anschließend um diese Quellflüsse bereinigt.

Ein Kandidat mit dem Namen oder der Wikidata-ID des Ziel-Hauptflusses sperrt die Erkennung vollständig. Der Fall gilt dann als mögliche unvollständige Hauptlauf-Fortsetzung und erzeugt nur einen Konsolen-QA-Hinweis. Diese Sperre ist entscheidend, um den früheren Oker-Sonderfall mit einem fehlenden Relationsmitglied nicht als echte Entstehung zu kaschieren. Die Reihenfolge lautet damit: Quellgewässer vor Quellfluss-Zusammenfluss vor einfachem Quellpunkt.

Das ältere Kompatibilitätsfeld verwendet weiterhin `source_kind = point|waterbody|confluence`. Die genauere Klassifikation steht in `source.kind`. Für `confluence` stehen die gleichrangigen Arme in `source_branches`; das Endpunktereignis heißt `formation`. Das SVG zeichnet sie symmetrisch und hinter dem Hauptlauf, mit diagonalen Chevrons zum gemeinsamen Node. Die Hauptflusskilometer enden dort, die Längen der Quellflüsse werden nicht aufgeschlagen. Die Debug-Infobox verlinkt deren Relationen beziehungsweise Ways und nennt vorhandene Wikidata-IDs.

Realer Referenzfall ist die Oker `Q701512`: Am Node `2331912573` enden die Große Oker (Relation `1657787`, Way `4999027`) und die Kleine Oker (Relation `2405418`, Way `224377527`). Der geprüfte Oker-Hauptlauf bleibt bis zu diesem Zusammenfluss rund `124,274 km` lang.

### Render-Testserie

`scripts/render-test-series.sh` erzeugt für zehn regionale Testfälle jeweils ein gemeinsames `river.json`, ein direkt verlinktes Standalone-SVG, ein Debug-SVG, ein Embedded-/Host-SVG und ein unverlinktes SVG sowie getrennte Logs. Die Dateinamen verwenden die Wikidata-ID: `Q1234-standalone.svg`, `Q1234-debug.svg`, `Q1234.svg` und `Q1234-unlinked.svg`. Das Skript verwendet vorhandene Caches, lädt fehlende Daten und kann mit `--refresh-cache` den Standalone-Lauf jedes Gewässers ausdrücklich aktualisieren; alle drei nachfolgenden Renderläufe verwenden dasselbe soeben berechnete `river.json` direkt als `--river-json-input`. Sie starten daher weder die OSM-Auswertung noch eine weitere Overpass-Abfrage. Schlägt der Standalone-Lauf fehl, werden die anderen Modi übersprungen. Einzelfehler werden in `summary.tsv` festgehalten und stoppen die restliche Serie nicht.

Das Skript bevorzugt `uv run --project "$repo_root" flussdiagramme`. Wenn `uv` fehlt, startet es die installierte Kommandohülle mit `PYTHONPATH=$repo_root/src`, sodass deren Python-Umgebung und Abhängigkeiten, aber der Code aus dem aktuellen Checkout verwendet werden. Damit rendert es nach einem Git-Update tatsächlich den ausgecheckten Quellstand und nicht versehentlich eine ältere Installation.

Die Liste ist direkt im Skript editierbar. Sie enthält `Q445057`, `Q701512`,
`Q884175`, `Q728884`, `Q2125403`, `Q1281562`, `Q451537`, `Q2138905`,
`Q19921168` und `Q21707224`. `Q2138905` ist der Rehberger Graben;
die zugehörige OSM-Wasserweg-Relation `534574` trägt dieselbe Wikidata-ID.

### Teststand des aktuellen Entwicklungszweigs

- `uv run --extra dev pytest -q`: 96 Tests bestanden;
- die frühere Sammeldatei `tests/test_project.py` ist ohne Änderungen an den
  Testkörpern in fünf fachliche Module für CLI/Pipeline, Graph/Hydrologie, SVG,
  GeoJSON/Manifest/Web und Regional/QA aufgeteilt;
- River-GeoJSON-Schema-2-Regressionsfälle prüfen eine fremde Schemaversion,
  Hauptlauf- und Diagrammobjekt-Struktur sowie fehlende, falsch typisierte,
  nicht-positive, boolesche, doppelte und insgesamt leere OSM-Identitätsarrays;
- Relationsgeometrie-Regressionsfälle prüfen verschachtelte Mitglieder in
  stabiler Reihenfolge, Zyklusschutz, fehlende Unterrelationen und den
  Catalogue-spezifischen Ausschluss der Rolle `tributary`;
- neue Fixture `tests/fixtures/multiway_side_stream.json`: drei Ways plus eigene Wasserweg-Relation werden als ein Seitenarm erkannt;
- Richtungsregression: zwei nur ungerichtet verbundene Zuflüsse bilden kein Seitennetz;
- Mehrportregression: eine Ausleitung und zwei Wiedereinleitungen werden zu einem Netz mit drei `connections` gruppiert;
- synthetisches SVG für sehr kurze Seitenarme visuell mit Inkscape geprüft;
- synthetisches SVG mit zwölf eng benachbarten Ereignissen visuell geprüft: Labels werden verteilt, Anker bleiben unverändert;
- globaler Label-Regressionsfall und Inkscape-Sichtprüfung: Ein Zufluss, eine Passage und ein Wehr auf praktisch gleicher Höhe werden seitenübergreifend verteilt; Labels derselben Seite halten 18 SVG-Einheiten Abstand, während ihre Anker unverändert bleiben;
- bereitgestellte Oder-Caches analysiert: falscher Sieber-Seitenarm beseitigt, gerichtete Mühlengraben-Netze mit einem oder mehreren Rückläufen erhalten;
- gezielt simulierter Oder-Abruf mit 163 Ways gerendert und visuell mit Inkscape geprüft;
- bereitgestellte Oder-Rohdaten im neuen `compact`-Preset gerendert: Ebenenabschluss, kurze und lange Seitennetze, runde Ecken sowie Richtungs-Chevrons visuell geprüft;
- SVG-Regressionen prüfen die Ebenenreihenfolge, beide Layout-Presets, halbierte Astlängen, den durchgängigen Kurzpfad sowie Port-/Spine-Chevrons;
- Skalierungsregressionen prüfen `uniform` als Standard, gleiche Abstände für ungleich verteilte Kilometerwerte, den weiterhin verfügbaren Modus `proportional`, die CLI-Auswahl und die Ablehnung unbekannter Werte;
- Relationsnamen-Regressionsfälle prüfen den Fallback für namenlose Zu- und Abfluss-Ways, den Vorrang eines vorhandenen Way-Namens, Relation-ID, Namensherkunft, Konsolen-QA-Hinweise und deren Abwesenheit im SVG;
- Quellgewässer-Regressionsfälle prüfen geschlossene Wasserflächen, Multipolygon-Relationen, den Ausschluss linearer Gewässer und flächenhafter Flussbetten, die nach oben offene untere Ovalhälfte mit Hauptlaufanschluss am unteren Rand, das passende Legendensymbol sowie Ebenenreihenfolge und Debugverlinkung;
- Quellfluss-Regressionsfälle prüfen die Erkennung zweier benannter, gerichteter Quellflüsse, Relations- und Wikidata-Identitäten, SVG-Ebenen und Chevrons sowie die Sperre durch eine Hauptfluss-Fortsetzung;
- Hauptlauf-Regressionsfall: Eine explizite Relationsrolle `side_stream`, `anabranch` oder `tributary` überstimmt eine identische Wikidata-Kennung am Way; solche Ways werden nicht mehr irrtümlich in den Hauptgraphen aufgenommen;
- Linienmerkmal-Regressionsfälle prüfen, dass Damm- und Wehr-Ways nicht in den hydrologischen Graph gelangen, als einzelnes Ereignis auf den Hauptlauf projiziert werden und ihre Match-Metadaten in JSON und Debug-SVG erhalten bleiben;
- Passage-Regressionsfälle prüfen Wasserflächen mit gemeinsamen oder enthaltenen Hauptpfad-Nodes, innere Multipolygonringe, lineare Stromschnellen, verschachtelte Breiten, die Ebenenreihenfolge hinter dem Hauptlauf und den Ausschluss aus dem hydrologischen Graph;
- Reale Oker-Daten wurden gegen Way `26199693` (Vorstaumauer) und Way `4933680` (Okerstausee) geprüft: Der Damm liegt als Ereignis innerhalb des durchflossenen Abschnitts, ohne als Nebenfluss aufzutreten;
- Grenzfall-Regressions- und Realtest: Ein Abschlussdamm mit einem gemeinsamen unteren Abschnittsnode teilt exakt den Anker des Gewässerrandes. Bei der Okertalsperre, Way `24866840`, und dem Okerstausee, Way `4933680`, beträgt er in beiden Modellen `116.99866355825593 km`;
- Fischpass-Regressionsfall: benannte und unbenannte Fischpässe bleiben standardmäßig unsichtbar, werden nur mit `--show-fish-passes` gerendert und tragen dann eine eigene Linienklasse und ein Vektorsymbol;
- JSON-/CLI-Regressionsfälle prüfen eindeutige OSM- und River-Optionsnamen, die rückwärtskompatiblen Aliase sowie das erneute Debug-Rendering aus einem gespeicherten River-Modell ohne OSM-Auswertung;
- OSM-QA-Regressionsfälle prüfen fehlende und doppelte Relationsmitglieder, fehlende Hauptlauf-Nodes, unverbundene Hauptlaufkomponenten, einen gegenüber dem übrigen Lauf umgekehrt gerichteten Way sowie unbekannte Hauptlauf-Wasserwegtypen; die realen Oker-Hauptdaten erzeugen keinen dieser Hinweise;
- Odertalsperren-Regressions- und Realtest: `flowline`- und zielgewässergebundene `pressurised`-Ways bleiben Teil des Hauptgraphen. Im bereitgestellten Oder-Datensatz endet der Hauptpfad nicht mehr am Node `3680923304`, sondern läuft über vier solche Ways bis zum vorhandenen oberen Ende `440433842` weiter;
- Söse-Regressions- und Realtest: Der Wechsel am Node `11460875414` vom `flowline`-Relations-Way `265083800` in den unterirdischen `river`-Pipeline-Way `42802326` bleibt durchgängiger Hauptlauf. Mit aktuellen OSM-Daten endet das Modell erst am Quellnode `1069202473` und erkennt Sösestausee sowie Sösetal-Vorsperre als durchflossene Abschnitte;
- Wasserflächen-/Damm-Realtest mit der aktuellen ergänzenden `is_in`-Abfrage: Ausgleichsbecken Odertalsperre (`15517021`), Odertalsperre (`15517024`) und Oderteich (`896062955`) werden als Passagen erkannt. Die Dämme `1034559980`, `1034559981` und `832480450` liegen über gemeinsame Gewässerrand-Nodes exakt an der jeweils näheren Passagegrenze;
- SVG-Dokumenttitel-Regressionsfall: Der Gewässername steht als Wurzel-`<title>` im erzeugten SVG;
- CSS-/Debug-Regressionsfälle prüfen die mitinstallierte Standardvorlage, eine benutzerdefinierte eingebettete Vorlage, eine korrekt maskierte externe Stylesheet-Referenz, den Ausschluss widersprüchlicher CSS-Optionen, belegungsabhängige Labelseiten und die reine SVG-Infoboxstruktur;
- CSS-Regressionsfälle prüfen zusätzlich die halbtransparente Wasserflächenfüllung und den dünnen, voll deckenden Rand über zentrale Custom Properties;
- Web-Regressionsfälle prüfen `zoomSnap: 0.25` als konfigurierbaren Standard und dessen Übergabe an die Leaflet-Karte;
- Web-Regressionsfälle prüfen außerdem den sichtbaren Namen Flussdiagram.me,
  die kanonische Basis-URL sowie die OSM- und Wikidata-Links im Seitenkopf;
- Web-Regressionsfälle prüfen Zoomstufe 14, die tatsächliche
  Linienüberschneidung und das sitzungsweite Vorladen und Caching der
  Detail-GeoJSON-Daten;
- Metadaten-Regressionsfälle prüfen die Rollen und unveränderten Tags der im
  River-JSON referenzierten OSM-Objekte sowie deren Namensdarstellung im Browser;
- Browser-Metadaten-Regressionsfälle prüfen Sprachfallbacks, Semikolon-getrennte
  OSM-Namen, konservative Schreibvarianten, den Promise-Cache und Wiederholungen
  nach fehlgeschlagenen Wikidata-Anfragen sowie Längen-, Quell- und
  Mündungswerte mit nachgeladenen Bezeichnungen;
- Ausgabe-/Link-Regressionsfälle prüfen die von der Wikidata-ID abgeleiteten Standarddateinamen, direkte relative Links, datenbasierte Host-Interaktion, vollständig deaktivierte Links, Embedded-SVGs ohne sichtbare Überschrift und die Weitergabe von Wikidata-IDs aus Way beziehungsweise Wasserweg-Relation in das River-Modell;
- die zweistufige Abfrage und der daraus erzeugte Oder-Datensatz wurden bereits anhand der bereitgestellten aktuellen Query-Caches, Rohdaten und SVG-Ausgabe geprüft; ein weiterer Lauf ist kein ausstehender Abnahmepunkt.

### Dynamische Legende

Die Legende ist optional und wurde verbessert, ist aber gestalterisch und bezüglich vieler gleichzeitig vorkommender Objektarten noch nicht endgültig abgenommen.

---

## 9. Bewusst für später vorgemerkt

- [ ] Bei `make setup` vor der Paketinstallation prüfen, ob der gewählte
  Python-Interpreter bzw. die bestehende `.venv` die Anforderung
  `requires-python` aus `pyproject.toml` erfüllt. Bei Abweichungen Pfad,
  Ist- und Sollversion sowie Hinweise zum Neuerstellen der Umgebung ausgeben.

### Private Curation Map für OSM und Wikidata

Eine spätere, getrennt aktivierte Curation-Ausgabe soll die bereits aus PBF und
Gewässergraph gewonnenen Erkenntnisse kartierbar machen. Sie ist kein Bestandteil
des öffentlichen Standard-Builds. Ein optionales, maschinenlesbares QA-GeoJSON
soll Findings mit `code`, `severity`, QID, OSM-Objekttyp und -ID, Geometrie oder
repräsentativem Punkt sowie einer menschenlesbaren Erläuterung enthalten. Ein
privater Map Layer kann daraus Marker beziehungsweise Linien anzeigen und anhand
der stabilen OSM-Identität direkt zu iD, zur OSM-Objektseite oder optional über
JOSM Remote Control führen. Rein clientseitiges Ausblenden ist kein Zugriffsschutz;
ein privates Deployment muss das Artefakt auf Ebene des Webservers schützen.

Preiswerte Structural QA wird seit Build-Report-Schema 2 ohne zusätzlichen PBF-
oder Overpass-Abruf vor dem Rendering gesammelt und benötigt keinen eigenen
Performance-Switch. Dazu gehören Waterway-Relations ohne Main Members,
ausschließlich als `side_stream` markierte Members, unbekannte Member Roles,
fehlende oder doppelte Members, fehlende Nodes, nicht unterstützte
`waterway=*`-Typen, mehrere Hauptrelationen für dieselbe QID und noch nicht
unterstützte verschachtelte Hauptrelationen. Die strukturierten Findings stehen
unter `qa.summary` und `qa.findings` und bleiben auch erhalten, wenn das
betreffende Diagramm anschließend nicht gerendert werden kann. Der
Mühlengraben `Q137864357`, Relation `20132815`, war der reale Referenzfall für
`waterway_relation_without_main_stream`: Alle zehn Ways waren versehentlich als
`side_stream` eingetragen. Die Software darf daraus nicht stillschweigend einen
Hauptlauf konstruieren.

Aus den ausgewerteten Graphen soll außerdem eine Curation-Candidate-Liste für
Wikidata entstehen. Für jeden sicher erkannten direkten Zufluss soll sie
mindestens QID und Name von Hauptfluss und Zufluss, Klassifikation, OSM-Way- und
Relations-IDs, Confluence Node, River Kilometre am Hauptfluss sowie die verwendete
PBF-/OSM-Provenance enthalten. Eigene Zuflüsse des Zuflusses werden weiterhin
nicht rekursiv aufgenommen. Ein separater, ausdrücklich gestarteter
Wikidata-Abgleich prüft anschließend, ob die entsprechende Tributary-Aussage
bereits vorhanden ist; dies gehört wegen Netzwerkzugriff und möglicher
Mehrdeutigkeit nicht in den normalen Renderer. OSM Node und Objekt-URLs dienen
als überprüfbare Evidence für die manuelle Curation. Vor automatisierten oder
systematischen Wikidata-Schreibvorgängen müssen Provenance, Reference-Modell und
Licence-Kompatibilität ausdrücklich geklärt werden. Zunächst werden nur
Vorschläge exportiert, niemals automatische Änderungen vorgenommen.

Benannte Gewässer ohne `wikidata=*` werden im selben privaten Layer als
`unlinked_waterway_candidate` dargestellt. Das bedeutet nicht automatisch,
dass kein Wikidata Item existiert: Vor dem Anlegen muss nach Name, Lage und
hydrologischem Zusammenhang auf mögliche bestehende Items und Dubletten geprüft
werden. Bei einem bestätigten neuen Item soll der Workflow anschließend das
OSM-Objekt mit der QID verknüpfen können. Reale Referenz bleibt der
Schmidtstalbach, OSM-Relation `19145558`.

### Locale und Sprache

Noch **nicht implementiert**:

- Locale-gerechtes Zahlenformat, z. B. deutsches `12,3 km` statt `12.3 km`;
- Wahl der bevorzugten Namenssprache, z. B. `name:de`, `name:pl`, `name:en`;
- sinnvolle Fallback-Regeln für mehrsprachige Namen.

Das sollte später zentral gelöst werden, nicht als verstreute String-Ersetzungen im Renderer.

### Separate CSS-Vorlage – umgesetzt

Das Standard-CSS liegt unter `src/flussdiagramme/styles/default.css` und wird als Paketdatei installiert. Ohne CSS-Option liest der Renderer diese Datei beim Erzeugen automatisch und bettet sie in das Standalone-SVG ein. `--stylesheet DATEI.css` ersetzt die vollständige eingebettete Vorlage für einen Lauf. `--stylesheet-reference PFAD_ODER_URL` erzeugt stattdessen eine XML-Stylesheet-Referenz; dieser Modus ist nicht standalone. Beide Optionen schließen sich gegenseitig aus.

Die Wasserflächendarstellung verwendet dort die zentralen Variablen
`--water-area-fill`, `--water-area-fill-opacity`, `--water-area-stroke`,
`--water-area-stroke-opacity` und `--water-area-stroke-width`. Standard sind
eine halbtransparente Füllung und ein dünner, voll deckender Rand. Passagen und
flächenhafte Mündungsgewässer verwenden dieselben Variablen; Stromschnellen
behalten ihre eigene gestrichelte Darstellung.

### Karten-Zoom – umgesetzt

Leaflet rundet das von `fitBounds()` berechnete Ergebnis mit dem Standardwert
`zoomSnap: 1` auf eine ganze Zoomstufe nach unten. Dadurch konnte der sichtbare
Ausschnitt trotz korrekter Hauptlauf-Bounding-Box nahezu doppelt so groß wie
nötig werden. Die statische Webanwendung verwendet nun den konfigurierbaren
Standard `zoomSnap: 0.25`. Der vollständige Hauptlauf und das bestehende
Padding bleiben sichtbar; echte Geometrieausreißer werden nicht abgeschnitten
und müssen weiterhin anhand des GeoJSON untersucht werden.

Die Übersicht lädt sichtbare Katalogkacheln ab der konfigurierten Mindestzoomstufe. Der kompakte Web-Index löst direkte Gewässerlinks auf, ohne den vollständigen Katalog oder das Manifest zu laden. Detail-GeoJSON, River-JSON und Web-SVG werden erst bei Gewässerauswahl geladen; der Kachelcache ist begrenzt. Siehe [docs/catalogue-tiles.md](docs/catalogue-tiles.md).

### Komplexe Sonderfälle

Siehe `SONDERFAELLE.md`. Diese Datei enthält frühere Überlegungen und ASCII-Skizzen zu Quellen, Zusammenflüssen, Ausleitungen, Gabelungen, Deltas, Querungen usw.

---

## 10. Projektstruktur und relevante Module

Aktuell relevant:

```text
src/flussdiagramme/
    cache.py
    catalogue.py
    cli.py
    geojson.py
    graph.py
    hydrology.py
    manifest.py
    model.py
    osm.py
    overpass.py
    passages.py
    pbf.py
    pipeline.py
    query_loader.py
    relation_members.py
    regional.py
    side_networks.py
    resources/
        queries/
            *.overpass
        web/
            index.html
            app.js
            app.css
            config.js
            fonts/
            vendor/
    sources.py
    svg_renderer.py
    water_features.py
tests/
    fixtures/
    test_cli_pipeline.py
    test_geojson_manifest_web.py
    test_graph_hydrology.py
    test_regional_qa.py
    test_svg_renderer.py
scripts/
```

Grobe Verantwortlichkeiten:

- `overpass.py`: HTTP-Abruf, Endpunkt-Fallback, Statusmeldungen
- `passages.py`: detection of traversed water areas and rapids plus projection
  and boundary snapping of dam and weir Ways
- `sources.py`: recognition of source waterbodies and grouping of named
  headwaters that form the main river at its source node
- `side_networks.py`: directed recognition and grouping of side networks
- `water_features.py`: shared classification and waterway-relation selection
  for OSM water features
- `cache.py`: Query-abhängiger JSON-Cache
- `catalogue.py`: spatial GeoJSON discovery index grouped by Wikidata ID
- `relation_members.py`: cycle-safe nested-relation traversal shared by
  River-GeoJSON and Catalogue geometry, with consumer-specific member filters
- `osm.py`: OSM-Rohdatenmodell
- `pbf.py`: build-time `osmium-tool` adapters and extraction profiles
- `geojson.py`: Kartenexport von Hauptlauf und interaktiven Diagrammobjekten aus Modell und Rohkoordinaten
- `graph.py`: Graphaufbau, Mündung/Hauptpfad/Distanzen
- `hydrology.py`: fachliche Orchestrierung, Ereignisse, einfache Nebenäste und Mündungsgewässer
- `manifest.py`: strict River-GeoJSON validation and a versioned web index
  with relative artefact paths
- `model.py`: neutrales River-Datenmodell
- `svg_renderer.py`: ausschließlich Darstellung
- `pipeline.py`: Orchestrierung
- `cli.py`: Kommandozeile
- `regional.py`: indexed, failure-isolated multi-PBF batch and static-site build
- `resources/`: installierte Standard-Queries und statischer Leaflet-Client;
  der Regional-Build bereitet die Webressourcen mit inhaltsbasierten
  Asset-Versionen im auslieferbaren Ordner auf

Der Webclient liefert B612 Regular und Bold sowie Libertinus Serif für Überschriften als lokale Paketressourcen aus.
Er bindet keine externen Font-Dienste ein und fällt bei Ladefehlern auf lokale
Systemschriften zurück. Herkunft und Lizenz der Schriftdateien sind im
Font-Verzeichnis dokumentiert.

`impressum.html` und `datenschutz.html` sind eigenständige statische Seiten ohne
JavaScript-Abhängigkeit und aus dem Kopf der Anwendung dauerhaft erreichbar.
Die Datenschutzerklärung nennt die technisch bedingte Übertragung der
IP-Adresse an den Webserver, an die OpenStreetMap-Kachelserver und beim
Öffnen eines Gewässers an die Wikidata-API. Sie hält außerdem fest, dass B612
lokal ausgeliefert wird und kein externer Font-Dienst beteiligt ist.

Die Diagramm-Karten-Interaktion ist OSM-ID-basiert umgesetzt. River-GeoJSON
Schema 2 enthält neben dem Hauptlauf explizit typisierte Geometrien für Events,
Nebenarme, Passagen, Quellarme sowie Quell- und Mündungsgewässer. Beim Hover oder
Tastaturfokus hebt die Webanwendung die zugehörige Geometrie temporär auf der
Karte hervor und entfernt sie beim Verlassen oder Ansichtswechsel. Die Zuordnung
verwendet ausschließlich `data-osm-*-id` und die korrespondierenden ID-Arrays im
GeoJSON; sichtbare Labels und räumliche Nähe sind keine Matching-Heuristik.

Die Webansicht verwendet für Übersicht und Flussdiagramm dieselbe Panelbreite:
höchstens 50 % des Arbeitsbereichs und auf großen Bildschirmen durch
`--side-panel-max-width` begrenzt. Außen gibt es keinen Gutter; die abgerundeten
Kanten bleiben an der inneren Trennfuge erhalten. Eingebettete SVGs verwenden
ihre native `viewBox`-Breite als Obergrenze, schrumpfen in schmaleren Panels
aber unter Beibehaltung ihres Seitenverhältnisses auf die verfügbare Breite.
Dadurch entsteht kein horizontaler Scrollbalken. Nach jedem Ansichtswechsel aktualisiert `invalidateSize()` im
nächsten Animation Frame die Leaflet-Kartengröße. Das anschließende
`fitBounds()` verwendet dadurch die tatsächlich sichtbare Kartenfläche.

Hydrologische Fehler nicht im Renderer „reparieren“. Wenn eine fachliche Klassifikation falsch ist, gehört die Korrektur in Datenakquise/Graph/Hydrologie oder in OSM selbst.

---

## 11. Tests und Verifikationsstatus

Es existieren lokale pytest-Tests mit synthetischen Fixtures.

Wichtig für zukünftige Aussagen:

- Eine minimale GitHub-Actions-CI führt pytest und die Bash-Syntaxprüfung der Testserie aus.
- The install-safe resource milestone contains 79 tests. The CI result remains
  the authoritative full-suite check. Record its fresh run number at the end of
  the work package.
- CI additionally builds a non-editable wheel, installs it in a fresh virtual
  environment and verifies the bundled default query, static web tree and CLI
  entry points from outside the repository.
- Die SVG-Ausgabe wurde mit synthetischen Fixtures und den bereitgestellten Oder-Daten in Inkscape geprüft.
- Geprüft wurden insbesondere Chevron-Richtungen, gerichtete Mehrport-Seitennetze, Sieber als Gegenbeispiel, Mühlengraben, Ebenenreihenfolge, kompakte und breite Layout-Presets, gleichmäßige und proportionale Vertikalskalierung, kurze abgerundete Seitenarme, Relationsnamen für normale Zu-/Abflüsse, Quellgewässer, die Oker-Entstehung aus Großer und Kleiner Oker, projizierte Damm-Ways, durchflossene und verschachtelte Abschnitte, Fischpassfilterung, River-JSON-Wiedereinlesen, OSM-QA, SVG-Dokumenttitel, CSS-Vorlagen, Label-Seitenwahl, Debug-Infoboxen und die OSM-ID-basierte Diagramm-Karten-Zuordnung in River-GeoJSON Schema 2.
- Ältere Angaben wie `5 passed` oder `11 Tests` beziehen sich auf überholte Zwischenstände und dürfen nicht als aktueller Status wiederholt werden.

Nie behaupten „Tests bestehen“, wenn sie nicht tatsächlich für den betreffenden Commit ausgeführt wurden.

---

## 12. Kommunikations- und Änderungsregeln

Für die weitere Zusammenarbeit besonders wichtig:

- Bei einer **Frage** über eine mögliche Funktion nicht automatisch implementieren. Erst implementieren, wenn der Nutzer das ausdrücklich beauftragt.
- Bestehendes Verhalten nicht nebenbei ändern.
- Keine stillen Heuristiken einführen, die OSM-Fehler hübscher aussehen lassen.
- Technische Aussagen gegen den aktuellen Repo-Stand prüfen.
- Bei visuellen Änderungen möglichst klein und CSS-semantisch arbeiten.
- Keine unnötige zusätzliche Komplexität oder Abhängigkeiten.
- Wenn eine Anforderung mehrdeutig ist, die konkrete Mehrdeutigkeit benennen statt eine weitreichende Interpretation umzusetzen.

---

## 13. Sinnvoller Start im nächsten Arbeitskontext

Ein neuer Chat kann mit etwa folgendem Auftrag beginnen:

> Wir arbeiten am Repo `bitnapper/Flussdiagram.me` weiter. Lies zuerst `PROJECT.md`. Das GitHub-Repo ist die technische Source of Truth. `SONDERFAELLE.md` ist Referenzmaterial, kein pauschaler Implementierungsauftrag. Lies vor Änderungen die betroffenen aktuellen Dateien und ändere nur das, was ich ausdrücklich beauftrage.

Danach zuerst den aktuellen visuellen Oder-Stand beurteilen, insbesondere die Chevron-Darstellung auf Hauptlauf, Zu-/Abflüssen und linearem Mündungsgewässer.


## Durchflossene Gebiete im regionalen PBF-Build

Der regionale Build liest Verwaltungsgrenzen (`boundary=administrative`, außer `admin_level=2` und `4`) und Schutzgebiete (`boundary=protected_area` oder `national_park`) in einem zweiten `osmium tags-filter`-Lauf aus den PBF-Dateien. Er baut daraus Polygone und schneidet sie mit dem berechneten Hauptlauf. Nur Abschnitte mit positiver Länge im Inneren zählen; bloße Berührungen und Grenzverläufe zählen nicht. Relationen mit fehlenden Mitgliedern, offenen Außenringen, verschachtelten Relationen oder ungültigen Polygonen werden übersprungen. Damit können abgeschnittene PBF-Extrakte unvollständige Ergebnisse liefern. Die Treffer stehen in `river.json` unter `metadata.traversed_areas` und erscheinen unter Gewässerdaten.

Für den regionalen Build ist Shapely erforderlich (`pip install -e .`). Eine leere Trefferliste bedeutet, dass in den geladenen PBF-Dateien keine passenden vollständigen Gebiete nachgewiesen wurden; sie belegt nicht, dass der Fluss außerhalb aller Verwaltungs- oder Schutzgebiete liegt. Wikidata-P131 wird nur auf positive Übereinstimmungen geprüft.
