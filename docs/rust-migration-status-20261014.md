# Wiederaufnahmestand vom 14. Oktober 2026

Aktueller Stand vom 15. Oktober: PR #421, #423 und #424 sind gemergt.
Die Fortsetzung `codex/native-svg-completion` baut auf dem main-Merge
`fa7c62da04cd0b09e2709b53f72ece3e9c8b09df` auf. Frühere PR-/Merge-Angaben
unten dokumentieren historische Zwischenstände.

## Merge-Bereinigung: aktueller Stand

Nur PR #421 gegen `main` ist noch offen. Die PRs #405–#418 sind als durch
#421 ersetzt geschlossen; sämtliche Änderungen und ihre Head-Commits sind
nachweislich im konsolidierten Branch enthalten. Keine Implementierung wird
verworfen. Die alten Branches bleiben vorerst erhalten.

Die Konfliktursache war die abweichende Git-Abstammung von #405: Der richtige
Quellbaum enthielt bereits die inzwischen gemergten Änderungen, während die
Historie noch am früheren main hing. Ein regulärer Merge-Commit verbindet
jetzt den vollständigen Branch mit main, ohne Force-Push oder Reset:
`5af7ece2489b5cda8c5c59fcc39d57fff94bc28c`, Eltern
`80fff223b044f7dc939ff356762d27669b8620a0` und
`258a9d593ea9dcc5e46a59d059002e7cf6b5ff71`.
Sein Tree `ab342957e1f1cce68da6cd99bebca6a2499ca23b` ist exakt der zuvor mit
4.667 Tests geprüfte Stand. GitHub bestätigt, dass #421 konfliktfrei mergebar ist.
Anschließend wird ausschließlich dieser Wiederaufnahmestand aktualisiert.

Vorgehen: Nach erfolgreicher CI nur #421 mergen. #405–#418 nicht zusätzlich
mergen oder neu öffnen. `main` nicht zurücksetzen; ein Revert ist nicht nötig.
Bis zur CI-Freigabe bleibt #421 ein Draft. Die Prüfungen und Implementierung
unten beschreiben die früheren Zwischenstände zur Nachvollziehbarkeit.

## Geprüfter Ausgangspunkt

GitHub `main`: `258a9d593ea9dcc5e46a59d059002e7cf6b5ff71` (Merge #404).
Alle fünf Jobs des Push-Laufs 38414028830 sind erfolgreich; lokal bestehen
3.486 Tests mit aktiviertem Rust-Worker. Rote frühere PR-Läufe sind damit kein
Beleg für einen defekten aktuellen main. Die früher gemeldete Schlussfolgerung
war zu weitgehend.

## Wiederherstellung und Fortsetzung

Die inzwischen geschlossenen PRs #405 bis #417 enthalten die weiteren Modell-, QA-, Metadaten-,
GeoJSON- und Manifeststufen. #418 war nur ein Recovery-Patch. Seine Implementierung
ist wiederhergestellt: Commit `0d07e720a92990a8397589d4a0cc4c3ba7f5e1bc`, Tree
`0332db8f5866325e18698fe3f0b7560a5b1eb9a8`. Native Dateischreiber veröffentlichen
erst nach Antwortprüfung und optionalem Bytevergleich atomar. Ausfälle erhalten
vorherige Dateien. Vollsuite: 4.629 Tests, Rust: 32, frisch gebauter Worker:
247 gezielte Exporttests. CI führt die gesamte Suite statt einer Dateiliste aus.

Die nächste Änderung `codex/native-pipeline-selection` baut auf #418 auf.
Sie ergänzt gemeinsame Modell-Backend-Auswahl, Weitergabe an beide Regional-
Workerpfade, Cache-Fingerprints einschließlich Worker-/Runtimeinhalt und den
Backendnachweis im Bericht/Renderzustand. Native Adapter erhalten jetzt auch
verschachtelte Feldreihenfolge für bytegleiche Dateien. Vollsuite: 4.667 Tests.
Sie ist eine ausdrückliche Entwicklungsoption; Python bleibt Standard.

## CI-Blocker

Der erneut gestartete #417-Lauf 38391030249 und der eigene #418-Lauf 38517946347
scheitern vor dem ersten ausgeführten Schritt. Job-Logs sind nicht abrufbar;
`BlobNotFound` bei älteren Läufen. Die konkrete externe Ursache ist unbekannt.
Keinen roten Lauf als erfolgreiche Testabnahme darstellen oder darauf mergen.
Die neuesten Head-SHAs und deren Push- und PR-Läufe direkt prüfen; die spezielle
Commit-Workflow-Funktion liefert nur PR-Ereignisse, nicht alle Push-Läufe.

## Statische Artefakte: anschließend umgesetzt

Die drei angeforderten Schritte sind umgesetzt und werden in drei separaten
Commits innerhalb des bestehenden konsolidierten PR #421 gesichert:

1. RiverModel-JSON: verlustfreier geordneter Transport, native Zahlenformatierung,
   UTF-8 und atomare Veröffentlichung, einschließlich freier Metadaten.
2. Webindex/Katalogkacheln: native GEOS-Geometrie, Browserzeilen, Serializer und
   SHA-256-Dateinamen; vorherige Kachelversion bleibt erreichbar.
3. Verbundene stehende Gewässer: native Kandidaten-/Relationsprüfung, STRtree,
   Gruppierung, Geometrievereinigung, geodätische Fläche/Uferlänge, Anschlussrollen
   und primärer Abfluss. Gespeicherte See-Diagramme können nativ aufgefrischt werden.

Die bisherigen Diagramm-SVGs bleiben bytegleich. Der damalige radiale Python-
Renderer wird im folgenden Schritt ebenfalls portiert. Sämtliche Python-Referenzpfade bleiben verfügbar und Standard.
Vollständige Suite: 4.788 Tests erfolgreich am frisch gebauten nativen Worker.
Nachweise und genaue Grenzen stehen in model-json-migration.md,
catalogue-tiles-migration.md, connected-waterbodies-migration.md und
migration-proofs/static-artifacts-reference-20261014.json.

## Radiale SVGs: nächster abgeschlossener Schritt

Rust berechnet nun auch See-Port-Anordnung, Textumbrüche, Labelabstände und SVGs
in eingebetteter und eigenständiger Form. Regionalbuild und Refresh verwenden die
bestehende Backendauswahl; native Dateien werden geprüft und atomar veröffentlicht.
Oderteich/Eckertalsperre bleiben bytegleich und wurden in Hell/Dunkel visuell
geprüft. Die finale Suite besteht mit 4.871 Tests (83 neue Radialfälle), dazu
32 Rust-Tests, Clippy, rustfmt und Wheel-Smoketest. Im Lastfall mit 24 langen Namen
bleiben die auch in Python vorhandenen abgeschnittenen/überlagerten Labels ein
offener Layoutfehler. Python bleibt Standard. Nachweis: radial-svg-migration.md und
migration-proofs/radial-svg-reference-20261014.json.

## Radiale Labels: anschließende Korrektur

Der oben dokumentierte Lastfall ist jetzt in Python und Rust korrigiert:
getrennte Textspalten, vollständige obere Beschriftungen, umbrochene Exporttitel,
passende SVG-Grenzen und Führungslinien außerhalb des unteren Textblocks.
42 neue Fälle prüfen vollständige Textblöcke; die vollständige Suite besteht mit
4.913 Tests, dazu 32 Rust-Tests, Clippy, rustfmt und Wheel-Smoketest.
Aktuelle Python-/Rust-Artefakte bleiben untereinander bytegleich, verändern aber
bewusst die bisherige Referenzdarstellung. Nachweis:
migration-proofs/radial-label-bounds-20261014.json.

## Fluss-Renderplan compact/wide: weiterer abgeschlossener Schritt

Rust berechnet Sichtbarkeit, Endpunkt-Unterdrückung, Legendenreihenfolge,
uniforme/proportionale Kilometerpositionen, Passage-Geometrie, Labelseiten,
gemeinsame Baselines und die Auswahl gemeinsamer Kilometerbeschriftungen für
compact und wide. Pipeline, Regionalbuild einschließlich eigenständigem Export
und gespeicherte River-JSON-Modelle verwenden die gewählte Backendauswahl.
130 neue Fälle, 64 bytegleiche Referenz-SVGs und blockierte Python-Planer belegen
den nativen Pfad. Final: 5.043 vollständige Tests, 32 Rust-Tests, Clippy, rustfmt
und Wheel-Smoketest erfolgreich. Nachweise: river-render-plan-migration.md und
migration-proofs/river-render-plan-reference-20261014.json.

Die vollständige SVG-Serialisierung aller Flusslayouts sowie der metro-Plan
bleiben Python. Die bestehenden compact/wide-Baselines im unteren Randbereich
werden für Parität unverändert übernommen. Python bleibt Standard.

## Metro-Renderplan: weiterer abgeschlossener Schritt

Auch die metro-Planung läuft jetzt nativ: gedrehte Textflächen, Auffächerung
mehrerer Anschlüsse am selben Kilometerpunkt, Zeilenabstände, Quell-/Mündungs-
Reservierungen, Viewport, Labelkoordinaten, Umbrüche und Kollisionssuche. Alle drei
Layouts verwenden unter rust/compare den nativen Plan; die Backendauswahl gilt
weiter für Pipeline, Regionalbuild und gespeicherte River-JSON-Dateien.

90 neue Metrofälle und 96 bytegleiche SVGs über alle drei Layouts sind geprüft.
Die finale vollständige Suite besteht mit 5.133 Tests, dazu 32 Rust-Tests,
Clippy, rustfmt und Wheel-Smoketest. Blockierte Python-Planungsfunktionen und
Regionalexporte belegen den nativen Pfad. Die ursprüngliche Zahlen-Schreibweise
bleibt einschließlich integer/float-Unterschieden an Hinderniskanten erhalten.
Nachweise: metro-render-plan-migration.md und
migration-proofs/metro-render-plan-reference-20261014.json.

SVG-Markup, Pfade, Symbole, Styles, Debugkarten und Links bleiben Python.
Python bleibt Standard; es erfolgt keine Leistungszusage.

## Hauptlauf-SVG: weiterer abgeschlossener Schritt

Rust serialisiert jetzt die Hauptlauf-Ebene mit unterirdischen Abschnitten und
geclippten Fließrichtungspfeilen für compact, wide und metro. Protokoll 58 liefert
die Ebene im bestehenden Renderplan-Aufruf mit. Der Adapter prüft XML, erlaubte
Elemente/Attribute, Linienidentitäten und Koordinaten; compare prüft die gesamte
Ebene gegen die Python-Referenz. Die Python-Referenz bleibt Standard.

69 neue Fälle prüfen bytegleiche vollständige SVGs, unterirdische Intervalle,
Null-Längen, blockierte Python-Serializer und den Erhalt bestehender Dateien bei
ungültigen Antworten. 96 vollständige SVGs mit unterirdischen Abschnitten sind
bytegleich. Die vollständige Suite besteht mit 5.202 Tests; 32 Rust-Tests, rustfmt,
Clippy und Wheel-Smoketest sind erfolgreich. Nachweise:
river-svg-main-stem-migration.md und
migration-proofs/main-stem-svg-reference-20261014.json.

Die übrigen Fluss-SVG-Ebenen, Symbole, Styles, Debugkarten und Links bleiben
Python. Es gibt keinen zusätzlichen Worker-Aufruf und keine Leistungszusage.

## Compact/wide-Nebenarm-SVGs: weiterer abgeschlossener Schritt

Rust serialisiert nun auch direkte Arm-Pfade, Gewässerkontakte, Nebenarm-Netze,
Tunnelumrisse und gerichtete Fließrichtungspfeile für compact und wide. Protokoll
59 liefert die Fragmente im bestehenden Plan-Aufruf. Distanzdaten und Anschluss-
rollen kommen aus dem Modell. Objektidentitäten erhalten getrennte Arme mit
identischer OSM-Way-ID; compare prüft die vollständigen Fragmentzeichenketten.

143 neue Fälle prüfen die Nebenarm-Serialisierung und Fehlerschutz. 96 vollständige
SVGs sind bytegleich mit Python und der vorherigen Hauptlauf-Stufe. Die vollständige
Suite besteht mit 5.345 Tests; 432 gezielte Fragment-/Renderplan-Tests, 32 Rust-Tests,
rustfmt, Clippy und Wheel-Smoketest sind erfolgreich. Nachweise:
river-svg-branch-migration.md und
migration-proofs/branch-svg-reference-20261014.json.

Diagonale Metro-Arme, Terminalarme, Interaktion, Labels, Symbole, innere Nebenarm-
Details und Debugkarten bleiben Python. Auch für Hitboxes und Symbole benötigte
Koordinaten werden weiterhin im Python-Assembler berechnet. Der Gesamt-SVG-Schreiber
ist noch nicht nativ; Python bleibt Standard, ohne Leistungszusage.

## Metro-Nebenarm-SVGs: weiterer abgeschlossener Schritt am 15. Oktober

Auch diagonale Metro-Arm-Pfade, Gewässerkontakte, Nebenarm-Anschlüsse und Spinen,
Tunnelintervalle sowie Fließrichtungspfeile werden jetzt nativ serialisiert.
Protokoll 60 liefert die Fragmente aus dem bestehenden Renderplan-Aufruf. Tunnel
werden an den tatsächlichen schrägen Anschlusssegmenten und am parallelen Lauf
beschnitten; zusammenhängende Zwei-Port-Arme bleiben zusammenhängend.

141 neue Metrofälle und 573 gezielte Fragment-/Renderplan-Tests prüfen Parität,
Transferrichtung, Null-/Kurz-Arme, große/wiederholte IDs und Fehlerschutz. Die
vollständige Suite besteht mit 5.486 Tests; 32 Rust-Tests, rustfmt, Clippy und
Wheel-Smoketest sind erfolgreich. 96 vollständige SVGs bleiben bytegleich zu
Python und zur zuvor gesicherten Nebenarm-Stufe. Nachweise:
river-svg-metro-branch-migration.md und
migration-proofs/metro-branch-svg-reference-20261015.json.

Terminalarme, innere Nebenarm-Details, Interaktion, Symbole, Labels und Debugkarten
bleiben Python, ebenso die für diese Elemente erforderlichen Koordinaten/Pfade.
Der Gesamt-SVG-Schreiber ist noch nicht nativ; Python bleibt Standard und es gibt
keine Leistungszusage.

## Terminal-Geometrie: weiterer abgeschlossener Schritt am 15. Oktober

Rust serialisiert nun Linien, Gewässerränder und Fließrichtungspfeile an Quelle
und Mündung: Vorfluter, Fortsetzungen, Quellgewässer, Quellzuführer, gerichtete
Mündungszuflüsse und mehrere Quellarme. Protokoll 61 liefert diese Fragmente im
bestehenden Plan-Aufruf. Bereits durch Passagen dargestellte terminale Seen
werden weiterhin unterdrückt; Metro-Quellarme berücksichtigen native Textbreiten.

217 neue Fälle und 790 gezielte Fragment-/Renderplan-Tests prüfen Parität und
Fehlerschutz. Die vollständige Suite besteht mit 5.703 Tests; 32 Rust-Tests,
rustfmt, Clippy und Wheel-Smoketest sind erfolgreich. 96 vollständige SVGs bleiben
bytegleich zu Python und der vorherigen Metro-Arm-Stufe. Auch vollständige native
SVGs funktionieren bei blockierten Python-Terminalbogen-/Fließrichtungshelfern.
Nachweise: river-svg-terminal-migration.md und
migration-proofs/terminal-svg-reference-20261015.json.

Beschriftungen, Links, Interaktion und deren Koordinaten, innere Nebenarm-Details,
Symbole, Legenden, Styles, Debugkarten und Gesamtschreiber bleiben Python.
Python bleibt Standard; es erfolgt keine Leistungszusage.

## Hauptlauf-Ereignissymbole: weiterer abgeschlossener Schritt am 15. Oktober

Rust serialisiert jetzt auch die Hauptlauf-Piktogramme, Fischpass-Glyphe sowie
Quell-/Mündungs-/Entstehungs- und Ersatzkreise. Protokoll 62 liefert die Symbole
mit nativen Endkoordinaten im bestehenden Plan-Aufruf. Modellindizes erhalten
getrennte Ereignisobjekte mit gleicher OSM-ID und unterschiedliche Positionen.
Ein neuer dichter Metrofall deckte außerdem ganzzahliges Layoutwachstum auf:
Die native Planung erhält jetzt den Python-Zahlentyp über Extents, Zeilen und
Plotwachstum, einschließlich der Reihenfolge gleich großer max-Operanden.

200 neue Fälle und 990 gezielte Symbol-/Fragment-/Renderplan-Tests prüfen Parität
und Fehlerschutz. Die vollständige Suite besteht mit 5.903 Tests; 32 Rust-Tests,
rustfmt, Clippy und Wheel-Smoketest sind erfolgreich. 96 vollständige SVGs bleiben
bytegleich zu Python und zur vorigen Terminal-Stufe. Vollständige native SVGs
mit allen Ereignisarten benötigen keine Python-Ereignis-/Fischsymbolfunktionen.
Nachweise: river-svg-event-symbol-migration.md und
migration-proofs/event-symbol-svg-reference-20261015.json.

Die vollständige Suite und die 990 gezielten Fälle wurden am frisch gebauten
optimierten Release-Worker geprüft. Der Wheel-Smoketest
verwendet das installierte setuptools ohne Build-Isolation.

Legenden, Nebenarm-Fischsymbole und Ereignisse innerhalb von Nebenarm-Netzen
bleiben Python, ebenso Beschriftungen, Interaktion, Styles, Debugkarten und
Gesamtschreiber. Python bleibt Standard; es gibt keine Leistungszusage.

## Vollständige Legendenebene: weiterer abgeschlossener Schritt am 15. Oktober

Rust serialisiert die gesamte Legende: Titel, Zeilenreihenfolge, Hauptlauf und
Pfeile, Arm- und Fischpassmuster, Passageflächen, Ereignispiktogramme sowie Quell-
und Mündungsgewässer mit allen Texten. Protokoll 63 liefert die Zeichenketten im
bestehenden Renderplan-Aufruf. Ereignis- und Legendensymbole teilen den nativen
Serializer und die Ereignistitel; Zahlenschreibweisen und IDs bleiben erhalten.

296 neue Legendenfälle und 1.286 gezielte Fragment-/Renderplan-Tests prüfen Parität
und Fehlerschutz. Die vollständige Suite besteht mit 6.199 Tests am frisch
gebauten Release-Worker; 32 Rust-Tests, rustfmt, Clippy und Wheel-Smoketest sind
erfolgreich. 96 vollständige SVGs bleiben bytegleich zu Python und der vorherigen
Ereignissymbol-Stufe. Vollständige native SVGs funktionieren bei blockierten
Python-Legenden-, Symbol- und Fließrichtungshelfern. Nachweise:
river-svg-legend-migration.md und
migration-proofs/legend-svg-reference-20261015.json.

Nebenarm-Fischsymbole sowie Ereignisse und Pfade innerhalb von Nebenarm-Netzen,
weitere Beschriftungen, Interaktion, Styles, Debugkarten und Gesamtschreiber
bleiben Python. Python bleibt Standard; es erfolgt keine Leistungszusage.

## Fortsetzung: native Nebenarm-Fischpass-Symbole (15. Oktober 2026)

Protokoll 64 liefert die Fischpass-Glyphen als Teil der bestehenden nativen
Nebenarm-Geometrie. Compact/wide verwenden den horizontalen Mittelpunkt oder
den Nebenarm-Lauf; Metro verwendet finale Label-Endpunkte beziehungsweise den
inneren parallelen Lauf. Umgekehrte Pfadrichtung, fehlende und doppelte Ports,
kurze und kollabierte Arme sowie die bisherigen Metro- und Transfer-Richtungen
bleiben erhalten. Hauptlauf, Nebenarme und Legende teilen den nativen Fisch-
Serializer. Python liest beim nativen Rendern nur die gecachten Fragmente.

217 neue Tests und 1.503 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 6.416 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige SVGs bleiben bytegleich zu Python und zur vorherigen Legenden-
Stufe. Zusätzlich stimmen 192 Fischpass-Konfigurationen bytegenau mit dem vorigen
committeten Python-Renderer überein. Vollständige native SVGs mit Hauptlauf- und
Nebenarm-Fischen sowie Legenden funktionieren bei gesperrtem Python-Fischhelfer.
Der Adapter verwirft fehlende/doppelte Symbole, falsche Identitäten, Titel,
Glyphen-Geometrie, Drehwinkel und nichtendliche Koordinaten vor dem Schreiben.
Nachweise: river-svg-branch-fish-migration.md und
migration-proofs/branch-fish-svg-reference-20261015.json.

Ereignisse und Pfade innerhalb von Nebenarm-Netzen, weitere Beschriftungen,
Interaktion, Styles, Debugkarten und Gesamtschreiber bleiben Python. Python
bleibt Standard; es erfolgt keine Leistungszusage und keine neue atomare
Veröffentlichung des vollständigen Fluss-SVGs.

## Fortsetzung: native Ereignissymbole in Nebenarm-Netzen (15. Oktober 2026)

Protokoll 65 ergänzt modellindizierte Nebenarm-Ereignisfragmente im bestehenden
Renderplan-Aufruf. Rust bestimmt die Position am parallelen Lauf oder an inneren
Routen einschließlich kurzer Arme, finaler Metro-Projektion, geklemmter Abstände
und Ersatzpositionen bei fehlenden Ports, Routen oder Pfadlängen. Ganzzahlige und
berechnete x-Koordinaten erhalten die bisherigen Zahlenschreibweisen. Hauptlauf,
Nebenarm-Ereignisse und Legende teilen denselben nativen Symbol-Serializer.

Parent- und Ereignisindex erhalten verschiedene Objekte mit gleichen OSM-IDs
sowie gemeinsam referenzierte Ereignisse an unterschiedlichen Nebenarmen.
Der Adapter prüft die vollständige geordnete Indexliste, Sichtbarkeit, XML,
Symbolidentitäten und Zahlengrammatik. Compare prüft jedes Symbol gegen separat
rekonstruierte Python-Referenzkoordinaten. Fehler erhalten bestehende Dateien.

348 neue Fälle und 1.851 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 6.764 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs sind gegenüber Python und der vorherigen Fischpass-
Stufe unverändert. 300 zusätzliche Nebenarm-Ereignis-SVGs stimmen bytegenau mit
dem vorherigen committeten Python-Renderer und Rust überein. Vollständige native
SVGs mit allen Nebenarm-Ereignisarten und Legenden funktionieren bei blockierten
Python-Ereignis-, Fisch- und Nebenarm-Symbolreferenzhelfern. Nachweise:
river-svg-side-event-migration.md und
migration-proofs/side-event-svg-reference-20261015.json.

Innere Nebenarm-Pfade und Fließrichtungspfeile, weitere Beschriftungen,
Interaktion, Styles, Debugkarten und Gesamtschreiber bleiben Python. Python
bleibt Standard; keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native innere Nebenarm-Routen (15. Oktober 2026)

Protokoll 66 ergänzt innere Routenpfade, gerichtete Fließrichtungspfeile und
getypte Spurabstände im bestehenden Renderplan-Aufruf. Rust verwendet dieselbe
Port-/Routenprojektion für Geometrie und Nebenarm-Ereignisse. Compact/wide erhalten
orthogonale Anschlüsse; Metro beschränkt die schrägen Knicke auch bei kurzen,
kollabierten und umgekehrten Abschnitten auf den tatsächlich verfügbaren Lauf.
Große Way-IDs und die vollständigen geordneten Way-Listen bleiben erhalten.
Python liest beim nativen Rendern nur gecachte Pfade, Pfeile und Spurabstände.

255 neue Fälle und 2.106 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 7.019 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs bleiben gegenüber Python und der vorherigen
Nebenarm-Ereignisstufe unverändert. 216 zusätzliche Routen-SVGs sind bytegleich
zu Python und zum vorherigen committeten Renderer. Vollständige native SVGs mit
mehreren inneren Routen funktionieren bei gesperrten Python-Routen-, Knick- und
Fließrichtungshelfern. Der Adapter prüft Parent-/Routenindizes, Pfad- und Way-IDs,
XML, Zahlengrammatik, endliche Koordinaten, eindeutige IDs und lokale Clip-Verweise.
Compare prüft auch die getypten Spurabstände; Fehler erhalten bestehende Dateien.
Nachweise: river-svg-side-route-migration.md und
migration-proofs/side-route-svg-reference-20261015.json.

Pfade und Pfeile der seitlichen Zuflüsse zu Nebenarmen, weitere Beschriftungen,
Interaktion, Styles, Debugkarten und Gesamtschreiber bleiben Python. Python
bleibt Standard; keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native seitliche Zuflüsse zu Nebenarmen (15. Oktober 2026)

Protokoll 67 ergänzt modellindizierte Pfad-/Pfeilfragmente für sichtbare Kinder
an Nebenarm-Läufen und inneren Routen. Native Spurabstände bestimmen den Anschluss;
Metro verwendet erst nach der endgültigen Labelplatzierung die tatsächlichen
Endpunkte. Compact/wide erhalten die bisherigen 58-/32-Einheiten-Längen und ihre
Zuflussrichtung unabhängig von der Kindart; Metro erhält Kind-/Transfer-Richtungen.
Gleiche Way-IDs und gemeinsam referenzierte Kinder bleiben nach Modellindizes
getrennt. Python liest native Geometriefragmente und baut weiterhin Labels,
Hitboxes, Links, Zugänglichkeit und Debugkarten zusammen.

239 neue Fälle und 2.345 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 7.258 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs bleiben gegenüber Python und der vorherigen Routen-
Stufe unverändert. 186 zusätzliche Zufluss-SVGs sind bytegleich zu Python und
zum vorherigen committeten Renderer. Vollständige native SVGs mit mehreren
Kindern funktionieren bei gesperrten Python-Kind-/Fließrichtungshelfern.
Der Adapter prüft geordnete sichtbare Parent-/Kindindizes, XML, Pfad-IDs/Klassen,
Zahlengrammatik, endliche Koordinaten, eindeutige Flow-IDs und lokale Clips.
Compare prüft alle Fragmentzeichenketten; Fehler erhalten bestehende Dateien.
Nachweise: river-svg-side-tributary-migration.md und
migration-proofs/side-tributary-svg-reference-20261015.json.

Weitere Beschriftungen, Hitboxes, Links, Barrierefreiheit, Passage-Markup,
Styles, Debugkarten und Gesamtschreiber bleiben Python. Bisheriges Fischpass-
und Tunnelverhalten der Kinder bleibt unverändert. Python bleibt Standard;
keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native Passage-Flächen (15. Oktober 2026)

Protokoll 68 ergänzt native Flächenrechtecke aus den endgültigen geordneten
Passage-Platzierungen. x/Breite, y, Mindesthöhe und begrenzte Rundung bleiben
bytegleich zur Referenz, einschließlich verschachtelter, kollabierter und
umgekehrter Intervalle sowie finaler Metro-Projektion. Der Adapter prüft jede
Modellindex-/Form-Zuordnung gegen die Platzierungsfolge und hält die Flächen
als geordnetes Tupel; gleiche OSM-IDs und mehrfach referenzierte Passage-Objekte
werden nicht über eine Identitätszuordnung zusammengezogen.

197 neue Fälle und 2.542 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 7.455 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs bleiben gegenüber Python und der vorherigen Zufluss-
Stufe unverändert. 156 zusätzliche Passage-SVGs sind bytegleich zu Python und
zum vorherigen committeten Renderer. Vollständige native SVGs mit tiefen
Verschachtelungen funktionieren bei gesperrtem Python-Flächenhelfer. Die
Validierung prüft Einzelrechteck, Modellindexfolge, Klasse/Attribute, feste
Zahlengrammatik, endliche Koordinaten, positive Größe und begrenzten Radius.
Compare prüft alle Formzeichenketten; Fehler erhalten bestehende Dateien.
Nachweise: river-svg-passage-shape-migration.md und
migration-proofs/passage-shape-svg-reference-20261015.json.

Beschriftungen, Führungslinien, Hitboxes, Links, Barrierefreiheit, Styles,
Debugkarten und Gesamtschreiber bleiben Python. Python bleibt Standard;
keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native Passage-Führungslinien und Hitboxes (15. Oktober 2026)

Protokoll 69 ergänzt pro geordneter Passage-Platzierung ein Fragmentpaar aus
optionaler Führungslinie und erforderlicher unsichtbarer Interaktionsfläche.
Rust verwendet endgültige Labelseite, Baseline, horizontale Übersteuerung und
gegebenenfalls den Labelabstand der Platzierung. Metro serialisiert erst nach
der finalen Kollisionssuche. Die Referenzschwelle von einer halben Einheit für
unsichtbare Führungslinien und der erforderliche leere Fragmentplatz bleiben
erhalten. Gleichnamige IDs und mehrfach referenzierte Passagen bleiben getrennt.

160 neue Fälle und 2.702 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 7.615 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs bleiben gegenüber Python und der vorherigen Flächen-
Stufe unverändert. 108 zusätzliche Interaktions-SVGs sind bytegleich zu Python
und zum vorherigen committeten Renderer. Vollständige native SVGs mit verschachtelten
Passagen funktionieren bei gesperrten Python-Flächen-, Interaktions-, Führungs-
linien- und Hitboxhelfern. Die Validierung prüft Indexfolge, Fragmentpaar, optionale
und erforderliche Pfade, IDs/Klassen, Attribute, aria-hidden, Zahlengrammatik und
endliche Koordinaten. Compare prüft alle Zeichenketten; Fehler erhalten Dateien.
Nachweise: river-svg-passage-interaction-migration.md und
migration-proofs/passage-interaction-svg-reference-20261015.json.

Texte, Führungslinien und Hitboxes anderer Ebenen, Links, Barrierefreiheits-
container, Styles, Debugkarten und Gesamtschreiber bleiben Python. Python bleibt
Standard; keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native Passage-Beschriftungen (15. Oktober 2026)

Protokoll 70 ergänzt vollständige Passage-Texte samt optionaler Debug-Verweise
in endgültiger Platzierungsfolge. Rust erhält sichtbare Namen, HTML-Escaping,
Unicode, Zeilenumbrüche und die bisherigen deutschen Titel-Ersatzwerte. Die
Gewässertitel teilen die native Tabelle mit der Legende. Label und Interaktion
verwenden dieselbe native Positionsauflösung; Metro serialisiert erst nach der
finalen Kollisionssuche. Beide Pläne halten nun den Debug-Modus als Kontext, damit
auch direkte Planvergleiche den richtigen Text-/Linkmodus prüfen.

298 neue Fälle und 3.000 gezielte Fragment-/Renderplan-Tests bestehen am frisch
gebauten Release-Worker. Die vollständige Suite besteht mit 7.913 Tests;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 vollständige Korpus-SVGs bleiben gegenüber Python und der vorherigen
Interaktionsstufe unverändert. 252 zusätzliche Beschriftungs-SVGs sind bytegleich
zu Python und zum vorherigen committeten Renderer. Vollständige native SVGs mit
verschachtelten Passagen funktionieren bei gesperrten Python-Flächen-, Interaktions-,
Führungslinien-, Hitbox-, Beschriftungs- und Debug-Verweishelfern. Die Validierung
prüft geordnete Indizes, Text-ID/Klasse/Ausrichtung, Attribute, endliche Koordinaten,
sichtbaren Text und den genauen lokalen Debug-Link samt Kindstruktur und Symbol.
Literal-CR wird nur für die XML-Prüfung normalisiert; Ausgabebytes bleiben erhalten.
Compare prüft alle Textzeichenketten; Fehler erhalten bestehende Dateien.
Nachweise: river-svg-passage-label-migration.md und
migration-proofs/passage-label-svg-reference-20261015.json.

Barrierefreie Passage-Container/Titel, Debugkarten, Texte und Interaktionen
anderer Ebenen, Links, Styles und Gesamtschreiber bleiben Python. Python bleibt
Standard; keine Leistungszusage oder neue atomare Gesamt-SVG-Ausgabe.

## Fortsetzung: native Passage-Container (15. Oktober 2026)

Protokoll 71 ergänzt öffnende Gruppe, Barrierefreiheitstitel und Gruppenabschluss
in endgültiger Platzierungsreihenfolge. Rust erzeugt ID, Typ-/Tiefenklassen,
Renderseite, OSM-Datenattribut, Rolle, zugänglichen Namen und Tastaturfokus.
Metro regeneriert die Container nach der endgültigen Seitenwahl. Titel und
aria-label erhalten die bisherigen deutschen Typnamen und Escapingregeln.
Die Adaptervalidierung prüft alle Attribute, Fragmentgrenzen und Titel sowie
Modellindex, Tiefe und Seite. Compare prüft zusätzlich die exakten Zeichenketten.

177 neue Fälle und 475 gezielte Container-/Beschriftungstests bestehen. Die
vollständige Suite besteht mit 8.090 Tests am frisch gebauten Release-Worker;
32 Rust-Tests, rustfmt, Clippy mit -D warnings und Wheel-Smoketest sind erfolgreich.
96 Korpus-SVGs und 252 zusätzliche SVGs sind bytegleich zu Python und zum
vorherigen committeten Renderer. Gesperrte Python-Container-, Barrierefreiheits-,
Flächen-, Interaktions- und Beschriftungshelfer verhindern die native Ausgabe nicht.
Nachweise: river-svg-passage-container-migration.md und
migration-proofs/passage-container-svg-reference-20261015.json.

Python montiert weiterhin die Fragmentplätze und Debugkarten. Texte und
Interaktionen anderer Ebenen, Styles und Gesamtschreiber bleiben Python.

## Fortsetzung: native Ereignisbeschriftungen am Hauptlauf (15. Oktober 2026)

Protokoll 72 ergänzt Führungslinien, Trefferflächen und Beschriftungstexte samt
Debug-Auslöser für alle sichtbaren Hauptlaufereignisse. Rust erhält die endgültige
Seite, Abstände, Baselines, geplante Textzeilen, kilometernahe Textreihenfolge und
bisherige Umbrüche. Metro regeneriert die Fragmente nach der finalen Labelplanung.
Gemeinsame Kilometerangaben, Mündungen und Quellfortsetzungen behalten ihr Verhalten.
Die Validierung prüft geordnete Modellindizes, Elemente und Attribute, Pfade,
endliche Koordinaten, sichtbare Texte, Zeilenstruktur und lokale Debug-Verweise.
Compare prüft zusätzlich die exakten Fragmente. Fehler erhalten bestehende SVGs.

296 neue Fälle und 716 gezielte Ereignis-/Renderplan-Tests bestehen. Die vollständige
Suite besteht mit 8.386 Tests am frisch gebauten Release-Worker; 32 Rust-Tests,
rustfmt, Clippy mit -D warnings und der separat ausgeführte Wheel-Smoketest sind
erfolgreich. 96 Korpus-SVGs und 240 zusätzliche SVGs sind bytegleich zu Python und
zum vorherigen committeten Renderer. Die native Ausgabe benötigt keine Python-
Ereignisbeschriftungs-, Führungs-, Hitbox-, Textreihenfolge-, Umbruch- oder
Debug-Auslöserhelfer. Nachweise: river-svg-event-annotation-migration.md und
migration-proofs/event-annotation-svg-reference-20261015.json.

Python montiert weiterhin Ereigniscontainer und Debugkarten. Texte und Interaktionen
anderer Ebenen, Links, Styles und Gesamtschreiber bleiben Python.

## Fortsetzung: native Ereignis-Container am Hauptlauf (15. Oktober 2026)

Protokoll 73 ergänzt öffnende und schließende Gruppen mit Ereignis-ID, Typklassen
und OSM-Identitätsattribut. Native Fragmente folgen den endgültigen sichtbaren
Modellindizes; gleiche IDs, gemeinsame Objekte, große IDs und node/None bleiben
erhalten. Die Validierung prüft Fragmentgrenzen, XML und alle Attribute; Compare
prüft die exakten Zeichenketten. Fehler erhalten vorhandene Ausgabedateien.

154 neue Fälle und 870 gezielte Ereignis-/Renderplan-Tests bestehen. Die vollständige
Suite besteht mit 8.540 Tests am frisch gebauten Release-Worker; 32 Rust-Tests,
rustfmt, Clippy mit -D warnings und separater Wheel-Smoketest sind erfolgreich.
96 Korpus-SVGs und 240 zusätzliche SVGs sind bytegleich zu Python und zum vorherigen
committeten Renderer. Die native Ausgabe funktioniert mit blockierten Python-
Ereigniscontainer-, Symbol-, Beschriftungs-, Führungs-, Hitbox-, Textreihenfolge-,
Umbruch- und Debug-Auslöserhelfern. Python montiert weiterhin die äußere Ereignisebene
und Debugkarten. Nachweise: river-svg-event-container-migration.md und
migration-proofs/event-container-svg-reference-20261015.json.

Die Umfangsschätzung für die vollständige Python-Ablösung liegt derzeit bei ungefähr
75 Prozent (Unsicherheit ±10 Prozentpunkte). Das ist keine aus Zeilen oder Tests
berechnete Kennzahl und kein verbleibender Zeitanteil. Die Begründung und offenen
Bereiche stehen in rust-migration-progress-20261015.md; Python bleibt Standard.

## Vollständiger nativer Fluss-SVG-Schreiber (15. Oktober 2026)

Auch sämtliche übrigen Nebenarm-/Terminaltexte, Container und Interaktionen,
Wasserweg-Links, Debugkarten und die vollständige Fluss-Dokumentmontage sind jetzt
nativ. Der Dokumentschreiber verwendet Modell, Optionen und Stylesheet-Inhalt oder
-Referenz; Python liefert keine vorbereiteten SVG-, Link- oder Kartenfragmente.
Alle drei Layouts nutzen denselben nativen Schreiber. Compare prüft weiterhin den
Plan und zusätzlich das vollständige SVG; fehlerhafte Dokumentantworten erhalten
bestehende Dateien. Native Gesamtausgaben funktionieren mit gesperrten Python-
Renderplan-, Serializer-, Link-, Debugkarten- und Barrierefreiheitshelfern.

8.720 vollständige Python-/Integrationstests am frischen Release-Worker, 180 neue
Dokumentfälle, 32 Rust-Tests, rustfmt, Clippy mit -D warnings und separater
Wheel-Smoketest bestehen. 768 zusätzliche Nebenarm-Komponenten und 2.208 vollständige
Dokumente sind bytegleich zu Python. Nachweise: river-svg-document-migration.md und
migration-proofs/river-document-reference-20261015.json.

Python bleibt Standard und orchestriert Modelle, Optionen und Stylesheets. Der
Plan wird derzeit an der bestehenden Validierungsgrenze und im Dokumentschreiber
zweimal berechnet. Persistente Orchestrierung und Abbau der JSON-/Prozessgrenzen
folgen als Nächstes; keine Leistungszusage oder neue atomare SVG-Veröffentlichung.
Die laufende Arbeitsliste steht in rust-migration-worklist-20261015.md.

## Persistenter Worker und gehaltene PBF-Datensätze (15. Oktober 2026)

Native Modell-/Compare-Pipelines teilen einen Worker je Prozess. Versionierte,
geordnete NDJSON-Anfragen unterstützen gehaltene Ergebnisse und Bindings;
native PBF-Handles ermöglichen wiederholte Graphberechnungen ohne vollständigen
Datensatzexport. Timeout/Abbruch beenden Worker und Kinder; Protokollvalidierung,
Fork-Schutz, Limits und Erholung nach fachlichen Fehlern sind geprüft.

8.762 vollständige Tests, darunter 80 gezielte Worker-/Pipelinefälle, 32 Rust-Tests,
frischer Release-Build, rustfmt, Clippy und installierter Wheel-Smoketest bestehen.
Nachweis und Grenzen: persistent-worker-migration.md und
migration-proofs/persistent-worker-reference-20261015.json. Das Haltebudget ist
keine harte RSS-Grenze; PBF-Import entsteht vor der Budgetprüfung. Python paketiert
weiterhin die fachlichen Modellschritte; ein vollständig nativer Modelltreiber
ist noch ausstehend.

## Gehaltene native Modellkomposition (15. Oktober 2026)

Hauptpfadauswahl verarbeitet gehaltene Graphen mit kompatibler Integer-/Tupel-
Mengenreihenfolge direkt im Worker. Ein erster Modellabschnitt verbindet PBF,
Graph/Pfad, Terminalbeweis/stehende Gewässer, Stammkilometer und Punktereignisse.
Eine weitere Stufe komponiert Passagen, native Polygongeometrie, Projektionen,
Bauwerke/Kreuzungen und Dammgrenzen. Datensatzrevisionen verhindern Fortsetzung
mit anderen oder inzwischen ersetzten Importen. Vollständige Datensätze/Graphen
verlassen diese zusätzliche Grenze nicht; gezielte Pointer-Abfragen lesen Teile.

8.876 Tests mit frischem Release-Worker und osmium, 122 gezielte Fälle, 33 Rust-
Tests, rustfmt, Clippy und separat installierter Wheel-Smoketest bestehen.
Nachweise: retained-main-path-migration.md, native-model-start-migration.md,
native-model-features-migration.md und migration-proofs/.

Der normale Gesamttreiber verwendet weiterhin die bisherigen Python-Adapter.
Interne Zwischengrenzen serialisieren JSON-Werte und Kopien; es gibt keine harte
RSS-Grenze oder Leistungszusage. Seitenlauf-/Transfer-, vollständige Quell-/
Mündungs- und finale Modellkomposition sind die nächste Arbeit.

## Gerichtete Endpunkte im gehaltenen Modell (15. Oktober 2026)

Ein weiterer nativer Fortsetzungsschritt berechnet Mündungsempfänger mit
Gewässer-/Richtungspriorität, bewiesene Elternzuweisungen und einen vorläufigen
Quellfortsetzungskandidaten aus demselben Datensatz-/Modellzustand. Alle Felder,
Uferseiten, Relationsrangfolgen und Identitäten sind exakt gegen Python geprüft.
Quellbildung und Umleitungsgeber müssen vor der endgültigen Quelle noch folgen.

8.933 vollständige Release-Tests mit osmium, 179 gezielte Fälle einschließlich
57 neuer PBF-Szenarien, 33 Rust-Tests, rustfmt, Clippy und installierter Wheel-
Smoketest bestehen. Der Single-CGU-Linkerworkaround gilt auch für Debug-/Tests.
Nachweis: native-model-connections-migration.md und zugehörige migration-proofs/.

## Verbleibende Umsetzung

1. Die vollständig native SVG-Ausgabe an realen visuellen Regressionen für alle Layouts,
   Hell/Dunkel, Labelkollisionen, Kilometer und Links abnehmen.
2. Gehaltenen Datensatz-/Graphzustand zur vollständigen nativen Modellkomposition
   ohne Python-Paketierung ausbauen; regionale Ressourcenlimits und Cache erhalten.
3. Restliche Regional-, Metadaten-, QA-, Einzugsgebiets- und Wikidata-CLI-Arbeit
   abschließen; aktuelle PBFs, Gesamtbuild-Zeit/RAM und Installationswege abnehmen.

Die vollständige Python-Ablösung ist noch nicht fertig. Der ursprüngliche Plan
und seine Paritäts-/Fallback-/Performancekriterien gelten weiter. Vor einer
Standardumschaltung bleiben echte Gesamtbuild- und Installationsabnahmen nötig.
