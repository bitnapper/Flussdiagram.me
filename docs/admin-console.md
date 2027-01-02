# Lokale Verwaltungsoberfläche

Die erste Ausbaustufe aus #691 liest einen vorhandenen Build und seine Berichte.
Sie benötigt keinen neuen PBF-Build, keinen Frontend-Build und keinen zusätzlichen
Serverdienst. Nach Aktualisierung der Python-Installation starten:

```sh
flussdiagramme-admin
```

Die Konsole öffnet `http://127.0.0.1:8765/` im Browser und bleibt im Terminal aktiv.
`--no-browser` unterdrückt das Öffnen; `--port 8766` wählt einen anderen Port.
`Strg+C` bricht wartende Aufträge und laufende Prozesse ab. Hat die
Nachverarbeitung bereits begonnen, wartet die Konsole auf deren Abschluss.
Erst wenn der Worker den letzten Auftragsstatus gespeichert und sich beendet
hat, gibt die Konsole das Auftragsverzeichnis für eine neue Instanz frei.
Native Builds mit `site/manifest.json` und ältere Builds mit `manifest.json`
werden unterstützt. Ohne `--output` öffnet die Konsole den in `BUILD_OUTPUT`
eingestellten Ordner relativ zum Projekt-Checkout. Die Einstellungen stammen
aus `--config`, `FLUSSDIAGRAMME_CONFIG` oder der lokalen
`config/build.local.conf`.
Ein explizites `--output dist-dach` hat Vorrang. Gib dabei den Buildordner
oberhalb von `site/` an.
Ein fehlender Buildordner wird angelegt; auch ein leerer oder nach Abbruch
unvollständiger Ordner kann geöffnet werden. Ohne Manifest bleibt die Bestandsansicht leer; Einstellungen,
Aufträge und Protokolle stehen weiterhin zur Verfügung.

## Speicherbedarf der Bestandsansicht

Die Konsole liest Manifest und Buildbericht eintragsweise. Für die Suche und
die Karte behält sie eine Übersicht im Speicher. Beim Einlesen des Buildberichts
merkt sie sich auch, welche Vorschauen bereits veröffentlicht wurden.
Vollständige Fehler- und Diagnoseeinträge legt sie komprimiert in einer
temporären Datei ab. Erst beim Öffnen eines Eintrags liest sie dessen Details.
Beim Wechsel des Bestands oder beim Beenden wird die Datei freigegeben.
Bei großen Builds sollte im temporären Verzeichnis genügend Platz für den
alten und den neuen Stand während des Wechsels verfügbar sein.

## QA-Befunde

Der Reiter „QA-Befunde“ zeigt die strukturellen Prüfungen aus
`structural_qa.findings` und die Modellprüfungen aus
`rivers[].qa.findings` des letzten Build-Berichts. Ältere Berichte mit
`qa.findings` auf oberster Ebene werden ebenfalls gelesen. Auch erfolgreich
veröffentlichte Gewässer können Hinweise oder Fehler enthalten. Der angezeigte
Schweregrad bezieht sich auf den jeweiligen Befund.

Kategorie, Schweregrad und Prüfquelle lassen sich mit der Suche nach Namen,
Kennungen und Meldungstext kombinieren. Die Zahlen im Kategoriemenü beziehen
sich auf alle Einträge der gewählten Ansicht. Die Trefferliste zeigt 50 Einträge pro Seite.

### Gemeinsame Befunde

Melden mehrere Flussmodelle denselben Befund für dasselbe OSM-Objekt, zeigt
die Liste ihn einmal. OSM-Typ und ID, Kategorie, Schweregrad, Meldung und
Prüfdaten müssen übereinstimmen. Strukturelle Befunde, Meldungen ohne
eindeutiges OSM-Objekt und Wiederholungen innerhalb eines einzelnen Modells
bleiben getrennt.

Unter „Betroffene Gewässer“ kannst du die zugehörigen Gewässer einzeln auf
der Karte oder in der Prüfliste öffnen. Die Suche findet auch die Namen und
Kennungen der weiteren Gewässer. Auf der Karte zählt der Befund bei jedem
betroffenen Gewässer. Die Aktionen „Für alle erledigt“ und „Für alle dauerhaft
ausblenden“ wirken auf die gesamte angezeigte Gruppe, auch wenn du die Liste
auf ein einzelnes Gewässer gefiltert hast.

### Erledigen und Ausblenden

„Erledigt“ blendet einen Befund bis zum nächsten Build aus. Die Konsole
speichert die Markierungen lokal in `qa-done.json` im Auftragsverzeichnis.
Sie bleiben beim Neustart erhalten. Sobald ein Build den Build-Bericht neu
schreibt, zeigt die Konsole die so markierten Befunde wieder an.

„Dauerhaft ausblenden“ gilt auch für künftige Builds. Unter „Ansicht →
Dauerhaft ausgeblendet“ sind die Einträge alphabetisch nach Kategorie gruppiert.
Dort kannst du eine gemeinsame Notiz speichern oder die Ausblendung aufheben.
Fehlt der Befund im aktuellen Build, bleibt der gespeicherte Eintrag bearbeitbar.
„Ausblendung entfernen“ sorgt dann dafür, dass der Befund bei erneutem
Auftreten sichtbar ist.

Die Konsole speichert diese Liste lokal in `qa-hidden.json` im Auftragsverzeichnis.
Bei gemeinsam ausgeblendeten Modellbefunden folgt die Ausblendung dem OSM-Objekt, auch
wenn sich die zugehörigen Flüsse ändern. Bei anderen Befunden und älteren
Einzelmarkierungen gilt weiterhin die jeweilige Gewässerkennung. Ändern sich
Prüfquelle, Kategorie, Schweregrad, OSM-Objekt, Meldung oder Prüfdaten, erscheint
der Befund wieder zur Prüfung. Der Build-Bericht bleibt unverändert.

Die Konsole prüft beide Dateien beim Laden unabhängig voneinander. Kann sie eine
Datei nicht lesen oder enthält sie ungültige Einträge, zeigt sie eine Warnung
mit dem Dateinamen und lässt die Datei unverändert. Die betroffenen Befunde
können deshalb wieder als offen erscheinen. Bei einem Fehler in `qa-done.json`
ist „Erledigt“ gesperrt. Bei einem Fehler in `qa-hidden.json` sind Ausblenden,
Wiedereinblenden und Notizen gesperrt. Die übrigen Funktionen bleiben verfügbar.

Sichere die betroffene Datei, korrigiere sie oder stelle eine intakte Kopie
wieder her und starte die Konsole neu. Erkennt die Konsole beim Speichern eine
zwischenzeitliche Änderung der Datei, bricht sie den Vorgang ab. Lade die
Befunde dann neu, bevor du die Aktion wiederholst.

Bei gruppierten Befunden gilt eine Entscheidung für die gesamte Gruppe.
Scheitert die Änderung im QA-Index oder das Speichern, bleibt die bisherige
Entscheidung erhalten. Die Konsole lädt bei Bedarf den Index und die
Kartenzähler beim nächsten Zugriff neu. Danach kannst du die Aktion wiederholen.

Die OSM-Links führen zu den einzelnen Objekten des Befunds. „In JOSM laden“
öffnet den Knoten, Weg oder die Relation über die lokale JOSM-Fernsteuerung.
Für Relationen lädt „Mit Mitgliedern laden“ zusätzlich die Mitglieder.
Beide Aktionen laufen im Hintergrund, ohne einen neuen Tab zu öffnen. Die
Rückmeldung erscheint direkt beim Objekt. JOSM muss auf dem Rechner mit
dem Browser laufen und die Fernsteuerung muss aktiviert sein. Die Befunde
selbst lösen keine Anfragen an JOSM aus. „Details“ zeigt die Prüfdaten.

Bei `disconnected_main_relation` ergänzt die Konsole fehlende Objektverweise
aus dem Manifest des Builds. Für jede dort zugeordnete Hauptlauf-Relation
stehen beide JOSM-Aktionen bereit. Dafür genügt ein Neustart der Konsole.

Die Konsole liest den Bericht mit `ijson` abschnittsweise und legt einen
temporären SQLite-Index an. Er wird bei geänderten Eingabedateien erneuert
und beim Beenden verworfen. Die öffentliche Website bleibt unverändert.
Für neue Prüfregeln muss ein neuer Build-Bericht erzeugt werden.

## Karte, Liste und Objektansicht

„Prüfbedarf“ enthält auch erfolgreich erzeugte Gewässer mit offenen
QA-Fehlern oder Warnungen. Hinweise allein sind über „Mit offenen QA-Befunden“
oder „Mit QA-Hinweisen“ zu finden. Weitere Filter grenzen die Liste auf
QA-Fehler oder QA-Warnungen ein. Die Übersicht zählt jeden betroffenen
Build-Eintrag einmal, unabhängig von der Anzahl seiner Befunde.
Erledigte und dauerhaft ausgeblendete Befunde zählen dabei nicht mit.

Die Füllfarbe eines Kartenpunkts zeigt den Status des Eintrags. Der Ring
kennzeichnet die höchste offene QA-Stufe. Der Kartentipp fasst die Zahlen
für alle Gewässer am Punkt zusammen. Zusätzliche Prüfberichte zum selben
Gewässer erhöhen die QA-Zahlen nicht.

„QA-Befunde anzeigen“ in der Objektansicht öffnet die Befunde genau dieses
Gewässers. „Auf Karte zeigen“ führt zum zugehörigen Build-Eintrag und zoomt
auf das Gewässer. Ohne Lage öffnet „In Prüfliste zeigen“ dessen Details.
Das × am Gewässerfilter hebt die Einschränkung auf. Befunde ohne zuordenbaren
Build-Eintrag bleiben in der QA-Liste verfügbar.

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
flussdiagramme-admin --output dist-dach \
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

Mit **SVG neu erzeugen (Vorschau)** lassen sich Fließgewässer und stehende Gewässer aus ihren
vorhandenen Modelldaten als separate SVG-Vorschau neu zeichnen. Für Fließgewässer
stehen Metro/Kompakt/Breit und gleichmäßige/proportionale Abstände zur Verfügung;
diese nutzen weiterhin die bestehende CLI. Stehende Gewässer nutzen den radialen
Rust-Renderer mit den gespeicherten Anschlüssen, ihrer Uferreihenfolge und dem
bereits bestimmten Hauptabfluss. Fluss-Layoutoptionen werden dafür nicht angeboten.
Die gespeicherte Wasserflächen-Geometrie liefert den Mittelpunkt; neue Anschlüsse
werden nicht berechnet. Fehlen gespeicherte Anschlüsse, nennt das Protokoll den
notwendigen Modell-Neubau. Die Vorschau ersetzt keine veröffentlichten Dateien;
ihre Übernahme ist ein eigener Auftrag (**SVG in Build übernehmen**). Online
erscheint das übernommene Diagramm erst nach dem Upload.
Gewässertypen bleiben auch bei gleicher OSM-/Wikidata-Kennung getrennt.
Beide Renderpfade verwenden standardmäßig den nativen Rust-Renderer. Falls der Worker
nicht über die normale CLI-Suche erreichbar ist:

```sh
flussdiagramme-admin --output dist-dach \
  --rust-command "$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry"
```

Dies ist eine SVG-Neuausgabe des vorhandenen Modells, keine neue OSM-Auswertung.
Die Integrationstests können beide SVG-Aufträge mit einem echten Rust-Worker
prüfen. Dazu den Pfad auf das vorhandene Binary setzen:

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry" \
  python -m pytest -q tests/test_admin_svg.py tests/test_admin_svg_publish.py
```

Die nativen Fälle verwenden gespeicherte Testmodelle für ein Fließgewässer und
eine Wasserfläche mit derselben Q-Kennung. Sie durchlaufen Vorschau und Übernahme
über die Auftragsliste und prüfen erzeugte SVGs sowie unveränderte Modelldateien.
Ohne diese Umgebungsvariable werden die nativen Fälle übersprungen. Es werden
keine PBF-Dateien benötigt oder Regionalbuilds gestartet.

Ein Auftrag kopiert sein Eingabemodell in sein eigenes Arbeitsverzeichnis und
schreibt dort `preview.svg`. Nach Prüfung kann **SVG in Build übernehmen**
gestartet werden. Ist die Vorschau bytegleich mit dem vorhandenen Diagramm,
protokolliert der Auftrag den Vergleich als erfolgreich. Datei und Änderungszeit
bleiben erhalten und es entsteht keine zusätzliche Sicherung.

Bei Änderungen sichert der Auftrag das bisherige SVG als `previous.svg` im
Auftragsordner. Erst nach vollständiger Sicherung ersetzt er das im Manifest
zugeordnete Diagramm atomar. Scheitert die Sicherung, bleibt das Ziel unverändert
und die Übernahme kann erneut gestartet werden. Modell, Geometrie und Manifest
werden nicht verändert.
Das gilt auch für Fließgewässer und Wasserflächen mit derselben Kennung.

Die Übernahme ist nur bei einem vorhandenen, eindeutig zugeordneten Ziel-SVG
verfügbar. Seit der Vorschau geänderte Modelle, Wasserflächen-Geometrien,
Manifeste, Ziel-SVGs oder Vorschau-Dateien verhindern die Übernahme. In diesem
Fall eine neue Vorschau rendern. Einbettungs- und Linkmodus des Ziel-SVGs bleiben
erhalten. Die Vorschau ist erst nach abgeschlossener Eingabeprüfung als fertig
markiert. Interne Prüfdaten werden nicht als Auftragsdownloads angeboten.

Native Build-Sperren schützen den Dateiaustausch. Ein Abbruch vor dem atomaren
Austausch lässt das alte SVG bestehen. Wurde das SVG bereits ausgetauscht, wird
der Auftrag anhand seines Übernahmebelegs auch nach einem Neustart als übernommen
erkannt. Ein Folge-Build bestimmt Darstellung und Layout wieder anhand seiner
eigenen Einstellungen. SVG-Neuausgaben ersetzen keinen PBF-/Modell-Neubau.

## Wikidata-Exporte

Gewässer mit einer Q-Kennung und vorhandenem Modell können den bestehenden
Gewässerexport starten, optional rekursiv für direkte Nebenflüsse. Er erzeugt
QuickStatements, den Markdown-Prüfbericht und eine zusätzliche JSON-Prüftabelle.
Die JSON-Tabelle erscheint anschließend automatisch als Karten-/Listenquelle.
Im Gewässerdetail kannst du die rekursive Prüfung, Neuanlagen für direkte
Zuflüsse ohne Wikidata-ID und die Abrufdaten für OSM und Diagramm wählen.
Vorgeschlagene Neuanlagen werden im Export gegen vorhandene Wikidata-Verknüpfungen geprüft.

Beim Start und beim Anklicken eines laufenden Wikidata-Exports im Kopfbereich
bleibt der ausgewählte Auftrag oben im Reiter „Aufträge“. Nach Abschluss
zeigt ein grünes Feld die Zahl der nicht leeren Befehlszeilen. Ein graues
Feld kennzeichnet einen leeren Export. Der Prüfbericht ist auch dann verfügbar.

Über **+ Zur Sammlung** kannst du Gewässer- und GKZ-Exporte vormerken.
Die **QuickStatements-Sammlung** unter dem ausgewählten Export bleibt im
lokalen Auftragsverzeichnis gespeichert. Vorgemerkte Aufträge sind von der
automatischen Bereinigung ausgenommen, bis du sie aus der Sammlung entfernst.
Ein neuerer Export desselben Gewässers ersetzt die Auswahl nicht automatisch.

**Gemeinsame Befehle anzeigen** führt die Exporte in der Reihenfolge des
Hinzufügens zusammen. Identische Einzelbefehle und identische Neuanlageblöcke
werden einmal ausgegeben. Bei unterschiedlichen Neuanlagen für dasselbe
OSM-Objekt musst du zuerst die betroffenen Exporte prüfen und die Auswahl
korrigieren. Kopiere die Vorschau oder lade sie als `sammlung.qs` herunter.
Die Ausführung erfolgt manuell in QuickStatements. Entferne ausgeführte
Exporte anschließend aus der Sammlung.

Nach Abschluss lässt sich im Auftrag `statements.qs` herunterladen oder
über **QuickStatements anzeigen** direkt lesen und kopieren. Der Link
**QuickStatements öffnen** führt zum Importwerkzeug. Prüfe die Befehle vor
dem Ausführen.

Nach dem Ausführen der Neuanlagen in QuickStatements kannst du im selben
Admin-Auftrag **Neue QIDs abrufen** wählen. Die Konsole sucht die neuen
Zuordnungen über die OSM-Relations- oder Wege-ID in den CREATE-Blöcken. Bei
eindeutigen Treffern prüft sie die aktuelle OSM-Objektversion und erzeugt eine
`.osc`-Datei mit den fehlenden `wikidata=Q…`-Tags. Bereits gesetzte Tags,
mehrdeutige Zuordnungen und noch nicht auffindbare Items stehen in der Ergebnisliste.
Fehlt ein Treffer im SPARQL-Index, prüft die Konsole zusätzlich den Suchindex.
Sind die Items bereits sichtbar, kannst du ihre QIDs gesammelt unter
**Bekannte QIDs** eingeben und erneut **Neue QIDs abrufen** wählen. Dann werden
die Aussagen direkt am Item gelesen und anhand der OSM-Kennungen zugeordnet.
Die Reihenfolge der eingegebenen QIDs spielt dabei keine Rolle.

Öffne die heruntergeladene Datei in JOSM über **Datei → Öffnen** und prüfe die
Änderungen. Lade bei Bedarf die fehlenden Mitglieder oder Wegknoten in JOSM
nach. Das Hochladen erfolgt in JOSM.

Die Export-CLI unterstützt dafür unabhängig von der Konsole:

```sh
flussdiagramme-wikidata-tributaries-export Q701512 --dist dist-dach \
  --review oker-review.md --review-json oker-review.json \
  --quickstatements oker.qs
```

Freigegebene Neuanlagen können über `--confirm-missing` im
[Zufluss-Export auf der Kommandozeile](wikidata-tributaries.md#fehlende-zuflüsse-für-die-anlage-auswählen)
in dieselbe QS-Datei aufgenommen werden. Der Admin-Auftrag führt die Freigabe
zur Anlage neuer Items nicht aus.

Der GKZ-Export im Bereich **Aufträge** verwendet die importierten Einzugsgebiete
des gesamten Builds und erzeugt die bisherigen CSV-, Markdown- und
QuickStatements-Ausgaben. Diese Exporte benötigen Internetzugang. Die Konsole
schreibt keine Aussagen nach Wikidata und erweitert nicht die Freigaberegeln der
vorhandenen Exportprogramme.

In der Prüfliste erscheint pro Gewässer und Exportart nur der jeweils neueste
erfolgreiche Export. Ein fehlgeschlagener Folgeauftrag ersetzt ihn nicht.
Ältere Exporte stehen unter **Ersetzte Exporte** zum Download bereit, bis
die konfigurierte Aufbewahrungsfrist abläuft.

## Aufträge und lokale Begrenzung

Auftragsstatus, Vorschauen, Exporte und Logs liegen standardmäßig unter
`var/tmp/admin/<Buildname>/`, relativ zum Elternordner des Builds. Für
`dist-dach/` ist das `var/tmp/admin/dist-dach/`. Mit
`--state-dir /anderer/pfad` lässt sich ein eigener Ordner außerhalb des Builds
wählen. Jedes Auftragsverzeichnis gehört genau einem Build und wird gegen eine
zweite Konsole gesperrt. Bis zu 20 Aufträge können gleichzeitig warten oder laufen.
Die Konsole führt sie nacheinander aus.

Kann die Konsole einen neuen Auftrag nicht speichern, verwirft sie ihn samt
Auftragsordner. Scheitert das Speichern des Startstatus an einem Schreibfehler
wie fehlendem Speicherplatz, markiert sie den Auftrag als fehlgeschlagen und
startet kein Programm. In beiden Fällen muss
der Auftrag nach Behebung der Ursache erneut erteilt werden.

Ändert oder entfernt ein anderes Programm die `jobs.json` während des Betriebs,
zeigt die Konsole eine Warnung neben dem Auftragsstatus. Neue Aufträge und
Änderungen an der Aufbewahrungszeit werden abgewiesen. Wartende Aufträge und
die automatische Bereinigung pausieren. Erkennt die Konsole den Konflikt erst
beim Speichern des Startstatus, behält der Auftrag seinen Platz in der
Warteschlange und kann weiterhin abgebrochen werden. Die Startzeit wird erst
beim tatsächlichen Start eingetragen. Laufende Programme können weiterlaufen
oder abgebrochen werden. Statusänderungen bleiben zunächst nur im Speicher.

Sichere die extern geänderte Datei separat. Wenn du die zuletzt von der Konsole
gespeicherte `jobs.json` bytegenau wiederherstellst, speichert die Konsole
ausstehende Änderungen und setzt die Warteschlange automatisch fort. Sollen
Aufträge nicht mehr starten, brich sie vor der Wiederherstellung ab. Willst du
stattdessen die externe Fassung verwenden, beende laufende und wartende Aufträge
und starte die Konsole neu. Bei ungespeicherten Änderungen ist dafür Strg+C
nötig. Beachte dazu die Hinweise zur Notfallsicherung unten.

Bei einem Schreibfehler nach Abschluss oder Abbruch zeigt die Konsole eine
Warnung neben dem Auftragsstatus. Sie behält den aktuellen Stand im Speicher,
pausiert weitere Starts und versucht alle fünf Sekunden erneut zu speichern.
Ein Abbruch wirkt auch bei vollem Datenträger. Sobald das Speichern gelingt,
verschwindet die Warnung und die Warteschlange läuft weiter. Bereits ausgeführte
Aufträge werden dabei nicht wiederholt.

Bei anhaltendem Schreibfehler bitte vor dem Beenden Speicherplatz freigeben
oder die Schreibrechte prüfen. Beim nächsten Start markiert die Konsole noch
als wartend oder laufend gespeicherte Aufträge als unterbrochen.

**Notfallsicherung beim Beenden**

Scheitert beim Beenden mit Strg+C auch der letzte Versuch, ausstehende
Statusänderungen in `jobs.json` zu speichern, versucht die Konsole, den gesamten
Auftragsbestand separat als `jobs-recovery-<UTC-Zeitstempel>.json` im selben
Auftragsordner zu sichern. Die Datei enthält die Auftragsdaten einschließlich
der Aufbewahrungszeit. Protokolle und Ergebnisdateien werden nicht kopiert.
Die Konsole meldet den Pfad im Terminal. Fehlen auch dafür Speicherplatz oder
Schreibrechte, gehen die ausstehenden Änderungen verloren. Bei einem abrupten
Prozessabbruch ohne reguläres Beenden ist keine Notfallsicherung gewährleistet.

Beim Start weisen Terminal und Oberfläche auf die neueste Notfallsicherung hin.
Die Oberfläche prüft den Status mit der Auftragsabfrage alle vier Sekunden.
Nach dem Verschieben der letzten Sicherung verschwindet der Hinweis bei der
nächsten erfolgreichen Abfrage. Eine noch ungespeicherte Eingabe zur
Aufbewahrungszeit bleibt erhalten. Die Abfrage selbst löscht keine Aufträge.

Die Konsole liest weiterhin ausschließlich `jobs.json` als Auftragsbestand.
Sie übernimmt keine Sicherung automatisch und startet daraus keine Aufträge.
Solange mindestens eine Notfallsicherung im Auftragsordner liegt, pausiert
die Bereinigung für alle Aufträge. Protokolle, Vorschauen und Exporte bleiben
auch dann erhalten, wenn du eine kürzere Aufbewahrungszeit speicherst. Neue
Aufträge können weiterhin laufen. Kann die Konsole den Ordner nicht auf
Notfallsicherungen prüfen, pausiert sie die Bereinigung ebenfalls.

Vergleiche die Sicherungen mit `jobs.json` und bewahre vor Änderungen beide
Fassungen auf. Verschiebe alle geprüften Notfallsicherungen aus dem
Auftragsordner. Beim nächsten regulären Bereinigungslauf gilt wieder die
eingestellte Frist. Für eine sofortige Bereinigung kannst du die Frist unter
**Aufträge → Aufbewahrung** erneut speichern. Ein Neustart ist dafür nicht nötig.

Nach dem Ende des Prozesses bleibt der Auftrag während der Nachverarbeitung
aktiv. Das Protokoll ist weiterhin verfügbar. Abbrechen ist jetzt nicht mehr
möglich. Einen Build meldet die Konsole erst als abgeschlossen, wenn sie das
neue Manifest und die zugehörigen Berichte eingelesen hat. Fehlt das Manifest
oder ist es ungültig, schlägt der Auftrag auch bei Prozess-Exitcode 0 fehl.

Ein vorhandener Ordner wie `dist-dach-admin/` bleibt erhalten. Um den bisherigen
Auftragsverlauf am neuen Ort weiterzuverwenden, beende die Konsole und verschiebe
den gesamten Ordner vor dem ersten Start mit dem neuen Standardpfad:

```sh
mkdir -p var/tmp/admin
mv -T dist-dach-admin var/tmp/admin/dist-dach
```

Alternativ öffnet `--state-dir dist-dach-admin` den bisherigen Auftragsordner.

### Auftragsordner und Aufbewahrung

Neue Aufträge verwenden ISO-8601-Zeitstempel in UTC als Ordnernamen und Kennung,
zum Beispiel `2026-11-22T19:45:12.123456Z`. Damit sind die Unterordner zeitlich
sortierbar. Bestehende Hash-Kennungen bleiben gültig, damit gespeicherte
Übernahmebezüge erhalten bleiben.

Beim Öffnen eines Builds prüft die Konsole zuerst die gesamte `jobs.json`.
Bei einem ungültigen Bestand bricht sie das Öffnen ab. Sie überschreibt die
Datei nicht, registriert keine Auftragsberichte und löscht keine abgelaufenen
Aufträge. Die Fehlermeldung nennt den Dateipfad und bei fehlerhaften Einträgen
die Position in der Auftragsliste, beginnend mit 1.

Sichere vor einer Korrektur den Auftragsordner einschließlich `jobs.json`.
Bei abweichendem Build-Pfad prüfe zuerst, ob Ausgabe- und Auftragsordner
zusammengehören. Bei doppelten Kennungen prüfe die zugehörigen Protokolle
und Vorschauverweise oder stelle eine intakte Sicherung wieder her. Starte
die Konsole nach der Korrektur neu.

Unter **Aufträge → Aufbewahrung** lässt sich die Aufbewahrungszeit einstellen.
Standard sind **6 Tage**, zulässig sind 1 bis 3650 ganze Tage. Die Einstellung
wird im jeweiligen Admin-Auftragsordner in `jobs.json` gespeichert und bleibt
bei einem Neustart erhalten. Sie ist unabhängig von der Build-Konfiguration.

Die Frist beginnt mit dem Auftragsabschluss; bei älteren Beständen ohne
Abschlusszeit wird die Erstellungszeit verwendet. Abgelaufene abgeschlossene,
fehlgeschlagene, abgebrochene und unterbrochene Aufträge werden samt Protokollen,
Vorschauen, Exporten, SVG-Sicherungen und Historieneintrag gelöscht. Auch noch
nicht übernommene Vorschauen unterliegen dieser Frist. Laufende und wartende
Aufträge sowie ihre transitiv benötigten Quellaufträge sind geschützt.

Die Bereinigung erfolgt beim Start, beim Speichern der Aufbewahrungszeit sowie
im Leerlauf stündlich und vor weiteren Aufträgen, höchstens einmal pro Stunde.
Eine verkürzte Frist gilt beim Speichern sofort, auch für bisherige Hash-Ordner.
Solange die Bereinigung wegen einer Notfallsicherung pausiert, wird die neue
Frist erst beim nächsten freigegebenen Bereinigungslauf angewendet.
Manuell gelöschte Auftragsordner werden beim nächsten Bereinigen auch aus der
Historie entfernt. Unbekannte Ordner und Symlink-Ordner werden nicht verfolgt
oder gelöscht; Löschfehler werden in den Aufbewahrungseinstellungen angezeigt.
Die veröffentlichten Builddaten, PBF-Dateien und Build-Konfigurationssicherungen
werden durch diese Aufbewahrung nicht verändert.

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

Einzel-SVGs und PBF-Neuberechnungen beider Gewässertypen lassen sich separat
prüfen und anschließend übernehmen.
Der Upload ist als letzter Funktionspunkt ergänzt. Vollständige und inkrementelle Builds, der
Konfigurationseditor, PBF-Updates sowie die gezielte Neuberechnung eines
Fließgewässers aus PBF mit separater Vorschau und geprüfter Übernahme sind implementiert.

## Website hochladen

Unter **Aufträge → Website hochladen** verwendet **Upload prüfen** das vorhandene
`scripts/upload.sh` mit `--dry-run --itemize-changes`. Es zeigt die geplanten Änderungen
und Löschungen, überträgt aber keine Dateien. **Website hochladen** startet die
tatsächliche rsync-Synchronisierung. Beide Aufträge erscheinen mit Status,
Protokoll und Abbrechen in derselben Liste wie Builds und Exporte. Das geöffnete
Protokoll wird während des Laufs regelmäßig nachgeladen; rsync meldet Fortschritt
und zum Abschluss seine Statistik.

Die Konsole muss im Projekt-Checkout laufen oder mit `--project-root /pfad/zum/checkout`
gestartet werden. Erforderlich sind `scripts/upload.sh`, `scripts/project-config.sh`,
rsync und ein bereits funktionierender SSH-Zugang. Ziel und Ausschlussregeln
stammen aus dem bestehenden Skript; aktuell ist das Ziel
`burnus.net:/jails/flussdiagramme/usr/local/www/`. Die SSH-Konfiguration und
ein vorhandener SSH-Agent werden verwendet. Schlüssel und Hosteinträge werden
nicht über die Konsole eingerichtet. Der zusätzliche Skriptparameter
`--non-interactive` setzt SSH `BatchMode=yes` und `StrictHostKeyChecking=yes`:
fehlende Zugangsdaten oder unbekannte Hosts führen zu einem protokollierten
Fehler statt zu einer unsichtbaren Rückfrage.

Hochgeladen wird ausschließlich der öffentliche Ordner des geöffneten Builds,
bei nativen Builds also `dist-dach/site/`. Er muss Manifest, Webindex und
Flussverzeichnis enthalten. Ein Ordnerwechsel ist erst nach Abschluss aller Aufträge möglich. Die Konsole übergibt eine private minimale Konfiguration;
sie führt beim Upload keine dynamischen Zuweisungen aus `config/build.local.conf` aus.
Das Skript verwendet weiterhin Prüfsummen, verzögerte Dateiübernahme und seine
bestehenden Lösch- und Ausschlussregeln. Lokale Admin-Auftragsdateien liegen
außerhalb dieses Ordners.

Nur ein Upload oder Upload-Testlauf darf gleichzeitig warten oder laufen.
Beide Startknöpfe bleiben währenddessen gesperrt; der laufende Auftrag kann in
der Liste abgebrochen werden. Eine gemeinsame Lesesperre schützt die lokalen
Dateien während der Übertragung vor einem regulären nativen Build oder einer
geprüften Übernahme. Wartende Aufträge laufen nacheinander; ein Upload nach einem
Build verwendet den dann vorhandenen Stand. Der Testlauf bindet keinen späteren
Dateistand und ersetzt keine Prüfung nach weiteren Änderungen.

Ein Abbruch beendet die lokale Prozessgruppe einschließlich rsync/SSH. Bereits
auf dem Server übernommene Dateien werden nicht zurückgerollt; rsync veröffentlicht
keinen atomaren Gesamt-Snapshot. Ein erneuter Upload gleicht den Bestand wieder ab.
Nach einem Konsolen-Neustart werden unterbrochene Uploads nicht automatisch neu
gestartet.

## Fehlermeldungen verstehen

Bei fehlenden Hauptlaufkanten zeigt die Konsole „Unvollständiger Datenausschnitt“,
wenn Ways oder benötigte Knoten fehlen. „Nicht unterstützter Gewässertyp“ bedeutet,
dass alle ausgewählten Ways vorhanden sind und keiner als Hauptlauf verwendet
werden kann, weil sich kein unterstützter Gewässertyp ableiten lässt.
Die [Fehlerkategorien](missing-waterways.md#fehlerursachen-im-nativen-regional-build)
sind auch im Build-Bericht verfügbar.

Bei älteren Berichten oder unklarer Ursache erläutert „Kein nutzbarer Hauptlauf
gefunden“ die technische Meldung
`No main-river edges were found`: In den geladenen Daten gibt es keinen nutzbaren
Linienabschnitt des Hauptlaufs. Zu prüfen sind die zugeordneten Ways, ihre Rollen
in der Relation und die Vollständigkeit der Ways und Knoten im verwendeten PBF.
Die Meldung allein unterscheidet diese Ursachen nicht und belegt noch keinen
OSM-Datenfehler. Die technische Originalmeldung und vorhandene Build-Diagnosen
bleiben in der Objektansicht aufklappbar.


## Einzelnes Gewässer aus PBF neu berechnen

Die Konsole dafür mit denselben lokalen PBF-Dateien, dem Rust-Worker und der
Runtime-Konfiguration wie beim regionalen Build starten. Mehrere PBF-Dateien
werden durch wiederholtes `--pbf-input` angegeben:

```sh
flussdiagramme-admin --output dist-dach \
  --pbf-input /pfad/dach-latest.osm.pbf \
  --runtime-config /pfad/native-runtime.json \
  --rust-command /pfad/flussdiagramme-catalogue-geometry
```

`--osmium-command` wählt gegebenenfalls einen anderen Pfad zu `osmium-tool`.
`--native-cache-mib auto` verwendet die vorhandene Speicherbudgetberechnung;
zum Beispiel `--native-cache-mib 6144` setzt ein ausdrückliches MiB-Budget.
Nach OSM-Korrekturen zuerst bei Bedarf die lokalen PBF-Dateien aktualisieren,
beispielsweise mit dem PBF-Update im Bereich **Aufträge**.

1. Ein Fließgewässer oder eine veröffentlichte Wasserfläche auswählen. Bei
   Fließgewässern sind auch Fehlerfälle ohne veröffentlichtes Modell möglich.
2. **Aus PBF neu berechnen** starten. Die vollständigen konfigurierten PBFs werden
   eingelesen, aber nur dieses Q-/R-/W-Gewässer wird neu modelliert. Dabei gelten
   die gewählten Layout- und Abstandsoptionen. Verbundene Wasserflächen werden
   ebenfalls für die spätere Zuordnung vorbereitet. Für Wasserflächen gilt der
   unten beschriebene Ablauf ohne Fluss-Layoutoptionen.
3. Unter **Aufträge** SVG, Modell, GeoJSON und Protokoll prüfen. Alle Ergebnisse
   liegen separat im Auftragsverzeichnis; `dist-dach/site/` bleibt unverändert.
4. **Geprüftes Ergebnis übernehmen** startet einen eigenen Übernahmeauftrag.

Die Übernahme ergänzt bzw. ersetzt ausschließlich diesen Flusslauf und dessen
betroffene Wasserflächen. Andere veröffentlichte Flussmodelle, SVGs und GeoJSONs
werden nicht neu berechnet. Bei betroffenen Seen bleiben die Anschlüsse der
anderen Gewässer erhalten; ihre radialen Diagramme werden aus den zusammengeführten
Modellen neu erzeugt. Entfallene Anschlüsse des neu berechneten Flusses werden
entfernt. Mehrdeutige Zuordnungen von Wasserflächen brechen die Übernahme ab.

Manifest, Kataloggeometrie, Browser-Suchindex, Katalogkacheln, OSM-Objektindex,
Gewässerseiten und Sitemaps werden gemeinsam in einem vorbereiteten Website-
Snapshot aktualisiert. Der Build-Bericht erhält die neue Gewässerzeile sowie
`admin_updates` mit den Quelldateien und dem Zeitpunkt der Teilaktualisierung.
Die übrigen Laufzeitmessungen bleiben Angaben des ursprünglichen Gesamtbuilds.
Amtliche Einzugsgebiete/GKZ werden dabei nicht erneut importiert.

Wechselt ein OSM-Weg oder eine OSM-Relation zwischen Flusskennungen, bricht
die Übernahme des Einzel-Rebuilds vor dem Austausch ab. In diesem Fall
`make incremental` für die gesamte Region ausführen. So werden alte und neue
Kennungen gemeinsam im Katalog und in den veröffentlichten Dateien aktualisiert.

Die Übernahme benötigt exklusiven Zugriff auf denselben Build wie der native
Builder. Sie prüft, ob Ausgangsmanifest, Katalog oder Build-Bericht, PBF-Dateien,
Rust-Worker, Runtime-Konfiguration oder Ergebnisdateien seit der Vorschau geändert
wurden. Bei Änderungen muss eine neue Vorschau erstellt werden. Ein vollständiger
Snapshot benötigt zusätzliche Verzeichniseinträge und Platz für neue Dateien;
unveränderte Dateien werden über Hardlinks eingebunden. Die temporäre Vorbereitung
liegt neben dem Build und benötigt dasselbe Dateisystem.

Die Konsole schreibt JSON-Dateien und das Übernahmejournal zunächst in eigene
temporäre Dateien. Erst nach erfolgreichem Schreiben und Synchronisieren ersetzt
sie die jeweilige Zieldatei. Scheitert ein Journaleintrag während der Übernahme,
räumt die Konsole die temporäre Datei auf und stellt den bisherigen Build wieder
her. Nach Behebung der Ursache kann dieselbe Vorschau erneut übernommen werden,
sofern die Ausgangsdaten unverändert sind.

Ein dauerhaftes Übernahmejournal ermöglicht bei einem Prozessabbruch die
Wiederherstellung des vorherigen Stands. Beim Konsolenstart wird es vor dem Laden
des Manifests geprüft; eine bereits vollständig abgeschlossene Übernahme wird
nur noch aufgeräumt. Der globale Schnellstart-Cache und der Einzelcache des neu
berechneten Flusses werden ungültig gemacht, sodass der nächste reguläre Build
diesen Stand erneut prüft. Die ursprünglichen vollständigen Build-Einstellungen
bleiben unverändert.

### Eigenständige Wasserflächen-Neuberechnung

Bei einer Wasserfläche werden ihre gespeicherten OSM-Ways und -Relationen exakt
im aktuellen PBF gesucht. `osmium getid -r` liefert die aktuelle Ausdehnung aus
den referenzierten Knoten, auch wenn sich die Fläche seit dem letzten Build
verschoben oder vergrößert hat. Dazu wird das CLI-Programm `osmium-tool` benötigt.
Es werden keine PBF-Dateien heruntergeladen.

Der vorhandene native Regionalbuilder berechnet die Wasserfläche und die
Fließgewässer in ihrem Bereich als getrennten Kandidatenbestand. Daraus entstehen
neue Anschlüsse, Flächengeometrie, Modell und radiales Diagramm. Die Vorschau
enthält `waterbody.json`, `waterbody.geojson` und `preview.svg`. Die spätere
Übernahme ersetzt ausschließlich die ausgewählte Wasserfläche; veröffentlichte
Flussmodelle, GeoJSONs und SVGs bleiben erhalten. Suche, Kartenkacheln,
Objektindex und Gewässerseiten werden im gemeinsamen Snapshot aktualisiert.
Der Bericht ergänzt `admin_updates`, ohne die Ergebnisse des letzten vollständigen
Fließgewässer-Builds umzuschreiben.

Die Auswahl verwendet intern `waterbody:<Kennung>` und bleibt damit von einem
gleich benannten bzw. gleich gekennzeichneten Fließgewässer getrennt. Der
bisherige öffentliche Schlüssel wird erhalten. Namensähnlichkeit und räumliche
Nähe werden nicht zur Identitätszuordnung verwendet.

Fehlende oder auf mehrere neue Flächen verteilte OSM-Objekte, geänderte
Wikidata-Zuordnungen, fehlgeschlagene Flussberechnungen im Flächenbereich und
Anschlüsse an noch nicht veröffentlichte Fließgewässer verhindern die Übernahme.
In diesen Fällen den gesamten Bestand neu bauen. Der vorhandene native
Wasserflächenpfad benötigt belegte Fließgewässer-Anschlüsse; ein Ergebnis ohne
solche Anschlüsse wird deshalb ebenfalls abgelehnt.

Zusätzlich zu Manifest, PBFs und Werkzeugen werden die bisherigen Modell-,
Geometrie- und SVG-Dateien der Wasserfläche gegen Änderungen seit der Vorschau
geprüft. Das gemeinsame Übernahmejournal stellt nach einem Abbruch den vorherigen
Stand wieder her. Schnellstart- und Wasserflächen-Cache werden ungültig gemacht,
damit der nächste reguläre Build die Wasserfläche erneut prüft.
Hochladen und vollständige Builds bleiben separate Schritte.


## Build-Einstellungen bearbeiten

Der Reiter **Build-Einstellungen** liest standardmäßig `config/build.local.conf` im
Projektverzeichnis (`--project-root`, sonst aktuelles Arbeitsverzeichnis).
Eine bestehende `build.local.conf` aus dem Hauptverzeichnis kann mit
`mv -n build.local.conf config/build.local.conf` verschoben werden.
`FLUSSDIAGRAMME_CONFIG` wird wie bei den Betriebsskripten als
Dateiauswahl verwendet; mit `--config /pfad/config/build.local.conf` kann die Datei beim
Konsolenstart ausdrücklich gewählt werden. Der Browser darf keinen anderen
Dateipfad zum Schreiben auswählen. Die Konfiguration muss außerhalb des
Build-Ausgabeordners liegen.

Fehlt die ausgewählte Datei, legt die Konsole sie bereits beim Start mit privaten
Dateirechten an. `BUILD_OUTPUT` verweist dabei auf den mit `--output` geöffneten
Ordner; `PBF_REGIONS` startet mit `europe/dach`. Vorhandene Dateien, auch leere,
werden nicht überschrieben.

Auch bei bestehenden Konfigurationen ohne `BUILD_OUTPUT` zeigt das Formular den
mit `--output` geöffneten Ordner und schreibt ihn beim Speichern ausdrücklich fest.
Ein bereits eingetragener, abweichender Ausgabeordner bleibt erhalten und wird
als Abweichung angezeigt. **Ausgabeordner aus --output übernehmen** übernimmt den
geöffneten Ordner in den Entwurf. Beim Speichern öffnet die Konsole den
eingetragenen Ausgabeordner und lädt die Seite bei einem Wechsel neu.
Neue Aufträge verwenden dann diesen Build und seinen eigenen Auftragsverlauf.
Das gilt auch, wenn der gewünschte Ordner schon in der Datei eingetragen ist.
Andere offene Tabs müssen neu geladen werden. Laufende oder wartende Aufträge
sowie ein festes `--state-dir` verhindern den Wechsel. Ein explizites `--output`
bestimmt beim nächsten Start wieder den anfänglich geöffneten Ordner.

Bei den Geofabrik-Extrakten bietet ein filterbares Dropdown die verfügbaren
Bereiche aus `https://download.geofabrik.de/index-v1.json` an. **Hinzufügen**
übernimmt einen Bereich in die durch Leerzeichen getrennte Auswahl; erst
**Änderungen speichern** schreibt diese in die Konfiguration. Mehrere Bereiche,
ganze Kontinente und manuelle Eingaben bleiben möglich. Die Liste wird beim Öffnen
des Formulars geladen und für 24 Stunden unter `var/cache/geofabrik-regions.json`
zwischengespeichert. **Bereiche aktualisieren** lädt sie erneut. Ohne Netz bleibt
eine vorhandene Liste verfügbar; die manuelle Eingabe funktioniert auch ohne Cache.
Das Laden der Liste und die Auswahl starten keinen PBF-Download oder Build.

Das Formular zeigt außerdem die unter `<Projektverzeichnis>/var/pbf` vorhandenen
PBF-Dateien mit ihrer Größe. Im Dropdown werden passende lokale Dateinamen
markiert; unter der Auswahl steht, welche gewählten Extrakte lokal vorhanden sind
und welche beim Update erst heruntergeladen werden. Leere Dateien zählen nicht
als vorhandener Download; temporäre Download-Dateien und Symlinks werden nicht
als lokale Extrakte angeboten. Die Anzeige prüft Dateinamen und Größe, nicht den
Inhalt oder die Aktualität der PBF. **Datei neu laden** aktualisiert diese Ansicht.
Auch der Auftragsbereich zeigt den lokalen PBF-Bestand.

Wird eine PBF-Update-Anfrage abgelehnt, bleibt die konkrete Fehlermeldung am
Update-Button sichtbar, auch wenn spätere Statusabfragen erfolgreich sind.
Erst eine neue Start- oder Abbruchanfrage setzt diesen Hinweis zurück. Eine
verlorene Antwort wird weiterhin mit der Auftragsliste abgeglichen, bevor ein
erneuter Start zugelassen wird.

Das Formular unterstützt die in `config/build.conf.example` verwendeten
Einstellungen: Geofabrik-Extrakte, Ausgabeordner, Build-Engine, Workerzahl,
natives Speicherbudget, Rust-Worker, Runtime-Konfiguration sowie den optionalen
Import amtlicher Einzugsgebiete einschließlich Workerzahl und Cachepfad.
Nicht gesetzte Werte zeigen die Skript-Standards; Umgebungsvariablen und spätere
CLI-Argumente können sie beeinflussen. Insbesondere gilt ohne explizite Workerzahl
für Python der bisherige Standard 14 und für Rust `auto`.

**Änderungen speichern** prüft Werte und Kombinationen, schreibt geänderte
Zuweisungen als sicher zitierte Shell-Werte und erhält Kommentare sowie zusätzliche
Einstellungen. Bevor eine bestehende Datei ersetzt wird, wird daneben eine
datierte Sicherung mit dem Präfix `<Dateiname>.admin-backup-` und privaten Leserechten
angelegt. Neue Konfigurationen erhalten ebenfalls private Dateirechte.
Zwischenzeitliche Dateiänderungen führen zu einem Konflikt; der Entwurf bleibt
im Formular erhalten. **Datei neu laden** verwirft den Entwurf ausdrücklich und
liest den aktuellen Stand.

Die Konfiguration wird beim Lesen und Speichern nicht als Shell-Code ausgeführt.
Einfache, einzeilige Zuweisungen mit optionalem `export`, Anführungszeichen und
Kommentaren werden direkt geändert. Auch gültige Shell-Konfigurationen mit
Variablen, Berechnungen, eingebundenen Dateien oder mehrfachen Zuweisungen lassen
sich bearbeiten: Geänderte Formulareinstellungen stehen dann als sichere Literale
in einem verwalteten Block am Dateiende. Weitere Änderungen aktualisieren diesen
Block; der ursprüngliche Inhalt einschließlich Kommentaren bleibt erhalten.
Die ursprünglichen Berechnungen laufen beim späteren Build weiterhin; danach
überschreibt der Block die ausgewählten Werte.

Nicht statisch bestimmbare Werte sind ausdrücklich als dynamisch markiert und
bleiben im Eingabefeld leer. Unberührte Felder werden nicht gespeichert. Eine
bewusste Eingabe setzt einen festen Wert; auch ein absichtlich geleerter
Worker-/Runtime-Pfad kann so wieder die Skript-Standards wählen. Nur ungültige
oder unvollständige Shell-Syntax bleibt schreibgeschützt und muss im Texteditor
korrigiert werden. Die Prüfung mit `sh -n` wertet keine Ausdrücke aus.
Unbekannte Einstellungen werden nicht im Browser offengelegt.

Speichern startet keinen Build und ändert weder den ausgewählten Gewässerbestand
noch die Startparameter laufender Neuberechnungen. Die Datei gilt für die folgenden
Aufrufe der Betriebsskripte; neue Gesamtbuilds und PBF-Updates lesen ihre
Einstellungen daraus.

## Vollständige und inkrementelle Builds

Unter **Aufträge → Bestand neu bauen** kann zwischen **Inkrementell** und
**Vollständig** gewählt werden. Beide verwenden das vorhandene `scripts/build.sh` aus
`--project-root` (Standard: aktuelles Arbeitsverzeichnis). Rust und die ausdrücklich
konfigurierte Python-Engine behalten ihren bisherigen Skriptablauf einschließlich
des optionalen Einzugsgebietsimports. Es wird kein PBF-Download vorgeschaltet.

Einfache Build-Einstellungen werden beim Einreihen geprüft und als private
Konfiguration im Auftragsverzeichnis festgehalten. Bei komplexer Shell-Konfiguration
wird stattdessen die ursprüngliche Konfigurationsdatei privat kopiert. Erst der
ausdrücklich gestartete Auftrag wertet diese Kopie im Projektverzeichnis mit den
vorhandenen Skript-Defaults aus, etwa `BUILD_RUST_COMMAND="$PWD/rust/worker"` oder
`BUILD_JOBS=$(printf 2)`. Lesen der Einstellungen und Einreihen führen keinen
Shell-Code aus. Dynamische Werte müssen dafür nicht durch feste Formularwerte
ersetzt werden.

Nach der Auswertung werden die effektiven Einstellungen einschließlich des
Ausgabeordners geprüft, bevor `scripts/build.sh` starten oder bereinigen darf. Die
geprüften Werte werden als Shell-Literale festgehalten, sodass Ausdrücke nicht
zweimal ausgeführt werden. Zusätzliche Einstellungen bleiben im Auftragsprozess
verfügbar. Ausgaben und Shell-Fehler erscheinen im Protokoll; auch die Auswertung
kann abgebrochen werden. Änderungen der ursprünglichen Datei wirken sich erst auf
spätere Aufträge aus; eingebundene weitere Dateien werden beim Auftrag gelesen.
Beliebige zusätzliche Kommandozeilenargumente werden nicht angeboten. PBF-Extrakte stammen aus
`PBF_REGIONS` im Checkout; Startparameter für Einzelgewässer-Neuberechnungen
überschreiben diese Gesamtbuild-Einstellungen nicht.

`BUILD_OUTPUT` muss auf den in der Konsole geöffneten Ordner zeigen. Der Zielordner
wird in der Oberfläche und im Auftrag angezeigt. Ein vollständiger Build ist nur
für einen `dist-*`-Ordner direkt im gewählten Projekt-Checkout verfügbar und benötigt
die ausdrückliche Auswahl der Bereinigung im Formular. Das Skript prüft wie bisher
Werkzeuge und PBF-Eingaben vor dem Cleanup. Anschließend entfernt es den bisherigen
Buildinhalt und baut vollständig neu. Bei Abbruch oder Fehler nach der Bereinigung
kann der Bestand unvollständig bleiben; es gibt keine automatische Rücknahme.
Ein inkrementeller Build erhält die bisherigen Ergebnisse und prüft ihre
Wiederverwendbarkeit. `--resume` wird nicht angeboten.

Beide Varianten laufen in der Auftragswarteschlange mit Status, Protokoll und
Prozessgruppen-Abbruch. Builds und PBF-Updates aus Konsolen desselben Checkouts
werden gegeneinander gesperrt. Vorhandene native Build-Sperren werden vor dem Start
geprüft; der Unterprozess erwirbt seine nativen Sperren selbst. Externe Skriptaufrufe
verwenden das zusätzliche Konsolenschloss nicht und dürfen nicht parallel gestartet
werden. Nach Abschluss wird der Bestand neu eingelesen. Ohne Manifest bleiben
Auftragsliste und Neustartmöglichkeit erreichbar.

## PBF-Updates

Unter **Aufträge → PBF aktualisieren** wird das vorhandene `scripts/update-pbf.sh` aus
dem Projekt-Checkout aufgerufen. Standardmäßig sucht die Konsole im aktuellen
Arbeitsverzeichnis. Von einem anderen Ort aus das Projektverzeichnis angeben:

```sh
flussdiagramme-admin --output /projekt/dist-dach \
  --project-root /projekt
```

Der Startbutton wechselt während eines wartenden oder laufenden Updates zu
**Abbrechen** und beendet genau den angezeigten Auftrag über die vorhandene
Auftragssteuerung. Während der Abbruch angefordert bzw. noch nicht bestätigt ist,
bleibt der Button gesperrt. Erst nach einem Endstatus kann ein neues Update starten.

Unter **Build-Einstellungen → Lokale PBF-Dateien** prüft die Konsole beim
Laden die Sequenznummer aus dem PBF-Kopf gegen Geofabriks `state.txt`.
Ein grüner Pfeil reiht genau diesen Extrakt in die vorhandene Warteschlange
ein, unabhängig von der Build-Auswahl. Bei aktuellem Stand ist der Pfeil
grau und gesperrt. Ist der Server nicht erreichbar, bleibt ein manueller
Start möglich. Ohne passende Geofabrik-Quelle im Dateikopf bleibt die
Einzelaktualisierung gesperrt. „Datei neu laden“ prüft den Stand erneut.

Verschiedene Einzelupdates dürfen nacheinander warten. Doppelte Aufträge
für dieselbe Datei und gleichzeitige Anmeldungen von Gesamt- und
Einzelupdates werden abgelehnt. Die Sperre gilt bis zum Ende des Auftrags.

Status und Live-Protokoll werden alle vier Sekunden aktualisiert, auch wenn sich
der Auftragsstatus nicht ändert. Eine Aktivitätsanzeige kennzeichnet wartende und
laufende Updates. Das Protokoll zeigt die tatsächlichen Meldungen des Werkzeugs,
zum Beispiel Download-Prozente, Replikationssequenzen oder angewendete Änderungen.
Eine allgemeine Prozentzahl für Download und Diff-Verarbeitung wird nicht geschätzt.
Bei fehlender Statusverbindung wird die Unsicherheit angezeigt und ein weiterer
Start gesperrt. Bekannte aktive Aufträge können weiterhin abgebrochen werden.
Auch nach erneutem Laden der Seite wird ein vorhandenes Update wieder zugeordnet.

Die PBF-Dateien liegen wie bisher in `<Projekt>/var/pbf/`; das Ziel wird in der
Oberfläche angezeigt. Beim Einreihen wird eine private Kopie der gewählten
Konfigurationsdatei im Auftragsverzeichnis gespeichert. Änderungen an der Datei
beeinflussen einen bereits wartenden Auftrag nicht. Die Kopie wird nicht als
Download angeboten und erhält Dateirechte 0600.

Beim ausdrücklich gestarteten Update wertet das vorhandene Shell-Skript diese
Konfiguration wie beim normalen CLI-Aufruf aus. Daher verhindern beispielsweise
`BUILD_RUST_COMMAND="$PWD/rust/worker"` oder andere Shell-Anweisungen nicht mehr
die Verwendung von `PBF_REGIONS='europe/dach'`. Auch dynamische Extraktauswahlen
werden vom Skript aufgelöst und geprüft. Der Formular-Editor kann einzelne
Einstellungen am Dateiende überschreiben; bloßes Anzeigen führt keinen Shell-Code aus.
Die ausgewertete Auswahl erscheint im Auftragsprotokoll. Eine fehlende oder
ungültige Auswahl bricht vor dem Update ab; der Konsolenauftrag fällt nicht auf
den Standardextrakt zurück. Separat eingebundene Dateien und Umgebungsvariablen
werden zur Laufzeit gelesen und sind nicht Bestandteil der Dateikopie.

Das Skript nutzt vorhandene Geofabrik-Diffs mit `pyosmium-up-to-date` aus
python-osmium und `osmium` aus osmium-tool. Fehlen geeignete Ausgangsdaten,
Replikationsinformationen oder Werkzeuge, gilt der bisherige Rückfall auf einen
vollständigen Download. Ein vollständiger Download wird nicht ausdrücklich
erzwungen. Status, Abbruch und Protokoll nutzen dieselbe Auftragsliste wie Exporte
und Vorschauen. Ein zusätzliches Schloss verhindert gleichzeitige PBF-Updates
aus mehreren Konsolen mit demselben PBF-Verzeichnis. Externe Skriptaufrufe verwenden
dieses Konsolenschloss nicht; diese nicht parallel starten.

Das Update verändert den vorhandenen Build nicht. Anschließend einzelne
Fließgewässer aus den aktualisierten PBF-Dateien neu berechnen oder regulär
`make incremental` ausführen. Die beim Konsolenstart mit `--pbf-input` gewählten
Dateipfade bleiben maßgeblich; für Neuberechnungen müssen sie auf die aktualisierten
Extrakte zeigen.

## Aufgaben und Protokolle verfolgen

Der dauerhaft sichtbare Header zeigt laufende und wartende Aufgaben mit ihrer
Bezeichnung und ihrem Status. Ein Klick öffnet das zugehörige Protokoll im
Auftragsbereich. Bei einer fehlgeschlagenen Statusabfrage zeigt der Header
„Auftragsstatus unbekannt“; zuletzt bekannte aktive Aufgaben bleiben sichtbar.

Im Auftragsbereich steht das ausgewählte Protokoll vor den Start-Steuerelementen.
Ohne ausdrückliche Auswahl wird ein aktiver Auftrag angezeigt. Ein neuer Auftrag
aus der Oberfläche öffnet sein Protokoll; eine Auswahl über „Protokoll“ oder den
Header bleibt danach erhalten. Neue Ausgabe folgt automatisch, solange man am
Protokollende liest. Beim Zurückscrollen bleibt die Leseposition erhalten.

Die Auftragskarten stehen getrennt nach laufenden/wartenden, fehlgeschlagenen/
unterbrochenen und abgeschlossenen Aufgaben. Fehlgeschlagene und unterbrochene
Aufträge sind rot markiert; laufende und wartende blau. Die Statuswörter bleiben
zusätzlich sichtbar. Die Darstellung ändert weder Auftragsausführung noch
Abbruch- oder Übernahmefunktionen.

## Lokale Wartung

Unter **Build-Einstellungen → Lokale PBF-Dateien** lässt sich eine einzelne Datei
nach Bestätigung dauerhaft entfernen. Der Dateistand wird vor dem Löschen erneut
geprüft. Geänderte Dateien, Symlinks, beliebige Pfade sowie laufende oder wartende
Aufträge sperren den Vorgang. Die gemeinsame PBF-Sperre schützt zusätzlich vor
gleichzeitigen Builds und Updates anderer Admin-Konsolen. Konfiguration und Build
werden nicht verändert; ein späteres PBF-Update kann den Extrakt erneut laden.
Ungespeicherte Formulareingaben bleiben beim Aktualisieren der Dateiliste erhalten.

**Konsole beenden** im Header beendet nach Bestätigung den lokalen HTTP-Server
und die Auftragsverwaltung. Während Aufgaben laufen, warten oder der Status
unbekannt ist, bleibt der Button gesperrt. Auch der Server prüft die Warteschlange
erneut und weist das Beenden bei aktiven Aufgaben ab. Laufende Aufgaben werden
dadurch nicht automatisch abgebrochen. Nach erfolgreichem Beenden kann das
Browser-Tab geschlossen werden.

Konfigurationsänderungen sichern den vorherigen Inhalt unter
`<Dateiname>.admin-backup-<ISO-8601-Zeitpunkt-in-UTC>-<Kennung>` mit privaten
Dateirechten. Die Konsole legt die Sicherung erst unter ihrem endgültigen Namen
ab, wenn beide Dateien vollständig geschrieben sind und die ursprüngliche
Konfiguration unverändert ist. Scheitert das Schreiben oder Ersetzen, räumt
die Konsole die neuen Dateien auf. Die bisherigen Sicherungen bleiben erhalten.
Nach erfolgreichem Speichern bleiben die drei neuesten regulären
Admin-Sicherungen erhalten. Ältere werden entfernt, einschließlich der bisherigen
undatierten Admin-Sicherungen. Symlinks und andere Dateien bleiben erhalten.
Scheitert das Entfernen alter Sicherungen, meldet das Formular dies ausdrücklich;
die Konfiguration ist dann trotzdem gespeichert.
