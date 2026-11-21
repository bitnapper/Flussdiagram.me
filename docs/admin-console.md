# Lokale Verwaltungsoberfläche

Die erste Ausbaustufe aus #691 liest einen vorhandenen Build und seine Berichte.
Sie benötigt keinen neuen PBF-Build, keinen Frontend-Build und keinen zusätzlichen
Serverdienst. Nach Aktualisierung der Python-Installation starten:

```sh
riverfahrplan-admin --output dist-dach
```

Die Konsole öffnet `http://127.0.0.1:8765/` im Browser und bleibt im Terminal aktiv.
`--no-browser` unterdrückt das Öffnen; `--port 8766` wählt einen anderen Port.
`Strg+C` beendet die Konsole und bricht ihre laufenden/wartenden Aufträge ab.
Native Builds mit `site/manifest.json` und ältere Builds mit `manifest.json`
werden unterstützt. Als `--output` den Buildordner angeben, nicht dessen `site/`.

## Karte, Liste und Objektansicht

Die Übersicht verbindet Manifest, `build-report.json` und zusätzliche Prüftabellen.
Fließgewässer und stehende Gewässer werden getrennt geführt, auch wenn beide
dieselbe OSM- oder Wikidata-Kennung haben. Ihre Modelle, Diagramme und Geometrien
bleiben dem jeweiligen Gewässertyp zugeordnet. Build-Berichte ohne Gewässertyp
beziehen sich auf Fließgewässer; zusätzliche Prüftabellen können mit
`entity_kind=waterbody` ausdrücklich eine Wasserfläche auswählen.
Filter berücksichtigen Name, Kennung, Status, Quelle und Prüfgrund. Die Liste ist
seitenweise abrufbar; die Karte fasst räumlich benachbarte Einträge zusammen.
Punkte stehen für die Mitte der bekannten Bounding Box, nicht für eine exakt
lokalisierte Fehlerstelle. Bei Objektauswahl wird vorhandenes GeoJSON nachgeladen.

Auch bei fehlgeschlagenen Gewässern werden OSM-Relationen, Ways und Nodes aus
Build-Bericht, Manifest und vorhandenem `catalogue.geojson` zugeordnet und verlinkt.
Bei R-/W-Kennungen ist die OSM-Identität bereits durch die Kennung gegeben;
aus einer Q-Kennung wird keine OSM-ID abgeleitet. Fehlende Zuordnungen werden
ausdrücklich angezeigt. Fließgewässer und Wasserflächen bleiben dabei getrennt.

Für Fehlerfälle ohne Manifest-Eintrag wird eine Bounding Box aus dem vorhandenen
`catalogue.geojson` gesucht. Der Katalog wird Feature für Feature gelesen; seine
vollständigen Geometrien werden dafür nicht im Speicher gehalten. Nicht
verortbare oder nicht eindeutig zuordenbare Hinweise bleiben ausdrücklich in der
Liste. Es werden keine Koordinaten aus Namen oder Wikidata-Kennungen geschätzt.
Die Hintergrundkarte benötigt Internetzugang; Reports, lokale Geometrien und
Diagramme bleiben auch ohne Hintergrundkarte nutzbar.

Zusätzliche Berichte beim Start angeben, beliebig wiederholbar:

```sh
riverfahrplan-admin --output dist-dach \
  --report gkz-review.csv \
  --report gewaesser-review.json
```

CSV-Prüftabellen können `river_id`, `qid` oder `wikidata_id` zur Zuordnung,
`name`, `status` und `reason`/`message` enthalten. JSON verwendet eine Zeilenliste
oder `{"schema_version":1,"rows":[...]}`. Eine optionale `bbox` muss
`[west,south,east,north]` in WGS84 enthalten. Mehrdeutige Kennungen werden nicht
still auf ein Objekt reduziert. Markdown-Berichte bleiben lesbare Downloads;
für die Kartenansicht ist die strukturierte Tabelle maßgeblich.

## SVG-Vorschauen

In der Objektansicht lassen sich Fließgewässer mit vorhandenem River-JSON neu
zeichnen: Metro/Kompakt/Breit und gleichmäßige/proportionale Abstände. Die
Vorschau nutzt die bestehende CLI und den nativen Rust-Renderer. Falls der Worker
nicht über die normale CLI-Suche erreichbar ist:

```sh
riverfahrplan-admin --output dist-dach \
  --rust-command "$PWD/rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry"
```

Dies ist eine SVG-Neuausgabe des vorhandenen Modells, keine neue OSM-Auswertung.
Ein Auftrag kopiert sein Eingabemodell in sein eigenes Arbeitsverzeichnis und
schreibt dort `preview.svg`. Das veröffentlichte SVG sowie Manifest und
Build-Cache werden nicht ersetzt. Vorhandene Diagramme stehender Gewässer sind
anzeigbar; deren radiale Neuberechnung ist noch nicht Teil dieser Ausbaustufe.

## Wikidata-Exporte

Gewässer mit einer Q-Kennung und vorhandenem Modell können den bestehenden
Gewässerexport starten, optional rekursiv für direkte Nebenflüsse. Er erzeugt
QuickStatements, den Markdown-Prüfbericht und eine zusätzliche JSON-Prüftabelle.
Die JSON-Tabelle erscheint anschließend automatisch als Karten-/Listenquelle.
Die Export-CLI unterstützt dafür unabhängig von der Konsole:

```sh
riverfahrplan-wikidata-tributaries-export Q701512 --dist dist-dach \
  --review oker-review.md --review-json oker-review.json \
  --quickstatements oker.qs
```

Der GKZ-Export im Bereich **Aufträge** verwendet die importierten Einzugsgebiete
des gesamten Builds und erzeugt die bisherigen CSV-, Markdown- und
QuickStatements-Ausgaben. Diese Exporte benötigen Internetzugang. Die Konsole
schreibt keine Aussagen nach Wikidata und erweitert nicht die Freigaberegeln der
vorhandenen Exportprogramme.

## Aufträge und lokale Begrenzung

Auftragsstatus und Dateien liegen standardmäßig im Nachbarverzeichnis
`dist-dach-admin/`. `--state-dir /anderer/pfad` überschreibt dies; ein Pfad
innerhalb des Builds wird abgelehnt. Dieses Verzeichnis gehört genau einem
Build und wird gegen eine zweite Konsole gesperrt. Aufträge werden nacheinander
ausgeführt; maximal 20 können gleichzeitig warten oder laufen.

Browser schließen oder neu laden beendet keinen Auftrag. Abbrechen beendet die
Prozessgruppe einschließlich des Rust-Unterprozesses. Bestehende native
Build-Sperren werden beim Auftrag berücksichtigt. Nach unerwartetem Ende stehen
unfertige Aufträge auf **Unterbrochen**; sie werden nicht automatisch erneut
gestartet. Das Protokoll zeigt die letzten 64 KiB, die vollständige Datei bleibt
im Auftragsverzeichnis erhalten.

Der Dienst bindet ausschließlich an `127.0.0.1`. Schreibaktionen erfordern einen
pro Sitzung erzeugten Token und eine passende Herkunft. Dateizugriffe sind auf
bekannte Build-Artefakte und freigegebene Auftragsdateien begrenzt. SVGs werden
als Bilder angezeigt und mit einer einschränkenden Content-Security-Policy
ausgeliefert. Der Admin-Client liegt getrennt von den veröffentlichten
Webressourcen; `make website`/Upload kopieren ihn nicht in die öffentliche Seite.

## Weitere Ausbaustufen

Noch offen sind der Formular-Editor für die Shell-Buildkonfiguration, vollständige
Buildsteuerung sowie die gezielte Neuberechnung eines Modells aus PBF inklusive
konsistenter Übernahme in einen bestehenden Build. Dafür darf die Konsole nicht
einfach einen regionalen Einobjekt-Build über den vorhandenen Katalog schreiben.

## Fehlermeldungen verstehen

„Kein nutzbarer Hauptlauf gefunden“ erläutert die technische Meldung
`No main-river edges were found`: In den geladenen Daten gibt es keinen nutzbaren
Linienabschnitt des Hauptlaufs. Zu prüfen sind die zugeordneten Ways, ihre Rollen
in der Relation und die Vollständigkeit der Ways und Knoten im verwendeten PBF.
Die Meldung allein unterscheidet diese Ursachen nicht und belegt noch keinen
OSM-Datenfehler. Die technische Originalmeldung und vorhandene Build-Diagnosen
bleiben in der Objektansicht aufklappbar.
