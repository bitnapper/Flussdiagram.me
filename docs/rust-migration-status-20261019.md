# Migrationsstand am 19. Oktober 2026

Abgleich mit `main` 75a4155 nach #496: native Cachevorbereitung (Schema 117) gemergt;
anschließend vorbereitete Modell-QA (Schema 118) im separaten Änderungsvorschlag.
Zielpräzisierung vom 19. Oktober:
[Produktiver Rust-Kern und bewusste Python-Werkzeuge](rust-core-roadmap.md). Dieser Überblick ergänzt den ursprünglichen
[Migrationsplan](rust-migration.md); er ersetzt keine Abnahme einzelner Komponenten.
Eine Prozentzahl nach Dateien oder Zeilen wäre irreführend: Python enthält sowohl
Referenzalgorithmen als auch dünne Adapter und weiterhin eigenständige Werkzeuge.

## Vorhandener nativer Offline-Buildpfad

| Bereich | Stand |
| --- | --- |
| PBF-Datensatz und Katalog | Native Verarbeitung vorhanden; osmium bleibt externer Adapter. |
| Gewässermodell | Vollständige native Hydrologie einschließlich Graph, Hauptlauf, Ereignissen und Seitennetzen vorhanden. Python stellt weiterhin API-Objekte und validiert Übergaben her. |
| SVG/GeoJSON/Modellartefakte | Native Berechnung/Schreiber im auswählbaren nativen Pipelinepfad vorhanden. |
| Regionaler Batch | Native Vorbereitung, gehaltene Quellen/Modelle und begrenzte Modellparallelität vorhanden; Python koordiniert den Build. |
| Durchflossene Gebiete | Native Schnittberechnung und dateibasierte Modellergänzung integriert. |
| Stehende Gewässer | Vorbereitung aus der gehaltenen Quelle; Veröffentlichung in einem nativen Auftrag mit Python-Ausgabeprüfung. |
| Webkatalog/Kacheln | Native Berechnung; #490 liest geprüfte fertige Indizes über Dateien. |
| SEO-HTML | Schema 116 lokal abgenommen: Gewässerseiten, Verzeichnis, JSON-LD und Basis-URL-Anpassung nativ. Python bereitet Sortierung, Skalare und URLs vor. |
| Sitemap/robots.txt | Schema 115 lokal abgenommen: XML-Aufteilung und robots.txt nativ; URL-Aufbereitung bleibt Python. |
| Cachevorbereitung | Schema 117 berechnet den kompatiblen Fingerprint auf der gehaltenen Quelle; gültige Treffer überspringen den Python-Datensatzexport. [Vertrag und Messung](native-cache-preparation.md). |
| Objektverweis-Index | Schema 114 für Scan, Aggregation und Schreiben gemergt. Python wählt Eingaben/Cache und validiert/übernimmt Dateien. |

Die Komponenten sind damit nicht aus Python entfernt. Der Python-Pfad bleibt
Referenz und Rückkehrmöglichkeit; native Backends werden ausdrücklich ausgewählt.

## Letzte abgeschlossene Grenzen

| PR | Ergebnis | Nachweisgrenze |
| --- | --- | --- |
| #488 | Tag-/Provenance-Export statt vollständiger globaler Koordinaten/Topologie | Niedersachsen: 41,08 auf 2,39 MB Export; sechs Builds mit 608 gleichen öffentlichen Dateien. |
| #489 | Eine native Wasserflächen-Veröffentlichung statt vieler Einzelaufrufe | 130 auf einen RPC; 68,93 % weniger Pipe-Verkehr dieser Phase; sechs bytegleiche Builds. |
| #490 | Fertige Katalog-/Manifestdateien als geprüfte Kacheleingaben | 99,85 % weniger Pipe-Verkehr; Kachelphase im Median 4,533 auf 3,408 s; sechs bytegleiche Builds. |

Diese Prozentwerte gelten für unterschiedliche einzelne Datenübergaben und
dürfen weder addiert noch als Gesamtbeschleunigung gelesen werden. Die gemessene
Speicherspitze des gesamten Builds liegt weiterhin in früheren Quellen-/Modellphasen;
#490 weist keine Verbesserung dieser Spitze nach.

Für #490 wurden sämtliche 11.676 gesammelten Python-Testfälle erfolgreich geprüft:
11.651 initial, weitere 25 nach Wiederherstellung fünf fehlender, unveränderter
Repositorydateien. Das war kein einzelner vollständig grüner Lauf und kein CI-Lauf.
Der genaue [Prüfbericht](migration-proofs/full-suite-schema112-20261019.json)
hält diese Unterscheidung fest. Er gilt nicht automatisch für spätere Änderungen.

Der Schema-113-Schritt besteht 372 gezielte Python- und 72 Rust-Tests sowie
sechs bytegleiche Niedersachsen-Builds. Python-Modellreads fallen von 40 auf null,
die Objektindexphase von 0,124 auf 0,081 s. Für den gesamten Build ist dabei weder
eine Laufzeit- noch eine Speicherverbesserung nachgewiesen. Details:
[Native Objektverweise](object-identities.md).

Der vollständige Schema-114-Auftrag besteht die gesamte lokale Python-Suite
mit 11.845 Fällen in einem grünen Lauf, 74 Rust-Tests, Clippy, Formatprüfung und
den Installationstest. Sechs weitere Builds behalten 608 öffentliche Dateihashes
und den Cache-Inhalt (nur Modell-mtime normalisiert). Die Objektindexphase wird
um etwa 45 ms langsamer; der Pipe-Verkehr sinkt um 60,7 %. Daraus wird keine
Gesamtbeschleunigung abgeleitet. Details: [Objektindex-Veröffentlichung](object-publication.md).

## Verbleibende Arbeit am produktiven Kern

* Verbliebene Modell-/Datensatz-Rundreisen, Auswahl, Cache-Lookups und
  Validierungs-/Übernahmeadapter messen und entlang produktiver Aufträge bündeln.
* Regional-/CLI-Orchestrierung, Auftrags-/Speichersteuerung, Cacheverwaltung,
  betriebliche Metriken und Build-Berichte im eigenständig ausführbaren Rust-Kern
  zusammenführen; native Bibliotheken ohne Python zur Laufzeit auflösen.
* Größere reale frische und inkrementelle Builds messen, Ausgabeparität und
  Fehler-/Cacheverhalten absichern und erst danach eine Standardumschaltung prüfen.

## Bewusst verbleibende Python-Werkzeuge

Referenz-/Vergleichstests, Benchmarks/Profiler, Audits/Größenanalysen, Vorschauen,
Netzwerk-/Wikidata-Werkzeuge und geeignete Verwaltungshelfer dürfen Python bleiben.
Optionale Einzugsgebiets-/Höhenprofilwerkzeuge werden nur bei belegtem Rechenbedarf
im Kern portiert. Webressourcen-Kopieren/Versionieren und kleine SEO-Vorbereitungen
sind zurückgestellt, sofern sie keine gemessene Kernbremse sind. Der Python-Fallback
bleibt erhalten; es gibt keine neue Standard- oder Produktionsumschaltung.

Der erste Website-Schritt für Sitemaps und robots.txt besteht 11.905 Python-Tests,
76 Rust-Tests und sechs weitere Builds mit je 608 bytegleichen Dateien. Er fügt
einen nativen RPC und einen kleinen Laufzeitaufwand hinzu; HTML-Seiten,
Unicode-Sortierung, URL-Aufbereitung und Webressourcen bleiben Python. Details:
[Native Sitemaps](sitemaps.md). Die HTML-Serialisierung ist inzwischen über Schema 116 lokal abgenommen.

Schema 116 für SEO-HTML besteht 11.988 Python- und 78 Rust-Tests sowie sechs weitere
Builds mit jeweils 608 bytegleichen Dateien. Die HTML-Phase hat einen kleinen
zusätzlichen Aufwand; eine Gesamtbeschleunigung wird daraus nicht abgeleitet.
[Native SEO-HTML-Erzeugung](seo-html.md) dokumentiert Vorbereitung, Grenzen und
Messungen. Webressourcen-Kopieren/Versionieren werden jetzt zugunsten größerer realer
Profile und der zusammenhängenden nativen Kernsteuerung zurückgestellt.

Die erste Messung zur neuen Priorität ist [abgeschlossen](native-core-profile.md):
32 Gewässer, drei frische/inkrementelle Paare plus separater cProfile-Lauf,
1.056 gleiche öffentliche Dateien. Die inkrementelle Vorbereitung materialisiert
weiterhin vollständige Python-Datensätze und berechnet ihre Fingerprints.
Nächste Grenze ist deshalb die native Cachevorbereitung vor diesem Export,
anschließend die Verbindung von QA/Veröffentlichung mit der gehaltenen Quelle.


## Native Cachevorbereitung (Schema 117)

Die [Abnahme](native-cache-preparation.md) umfasst 12.026 Python- und 78 Rust-Tests,
fmt/Clippy und installierten Wheel-Smoke-Test. Zwölf Builds mit 32 realen Gewässern
liefern 1.056 bytegleiche öffentliche Dateien und identische Render-States/QA.
Im kontrollierten Vergleich mit derselben Binärdatei sinkt der Median frisch von
122,775 auf 108,962 s, inkrementell von 68,164 auf 49,387 s. Gültige Treffer exportieren
keine Gewässerdatensätze mehr. Ein inkrementeller Speichergewinn ist nicht belegt.
Nächste Grenze bleibt QA/Veröffentlichung auf gehaltenen nativen Daten für Fehltreffer;
Python-Referenz, Datenwerkzeuge und Messhelfer bleiben wie beschlossen erhalten.


## Modell-QA im nativen Batch (Schema 118)

Die [neue Grenze](native-batch-qa.md) berechnet Findings vor Freigabe des
nativen Gewässerdatensatzes und übergibt nur das QA-Ergebnis an die
Veröffentlichung. Python-Referenz und bisherige QA-Operation bleiben verfügbar.
Der restliche Datensatzexport für Veröffentlichung ist damit noch nicht entfernt.

Abnahme: 12.047 Python-Tests, 78 Rust-Tests, fmt/Clippy und installierter
Wheel-Smoke-Test; nach Wiederherstellung identische Quellen/Binärdatei und 117
gezielte Tests erneut erfolgreich. Vier reale Builds mit 32 Gewässern erzeugen
1.056 bytegleiche Dateien, identische Render-States und 383 gleiche Findings.
32 QA-Rückübertragungen mit 37.786.851 Request-Bytes entfallen frisch. Die
Einzelmessungen belegen keinen zusätzlichen Gesamtzeit-/Speichergewinn; Details
und Grenzen stehen in der verlinkten Abnahme. Nächster Schritt sind die übrigen
Veröffentlichungsadapter auf den gehaltenen nativen Daten.


## Fortschreibung vom 20. Oktober: Veröffentlichungs-Records (Schema 119)

`main` 7e67420 enthält #499 und vorbereitete QA. Der anschließende separate
[Änderungsvorschlag](compact-native-publication-records.md) materialisiert
Geometrie-/Metadatenabhängigkeiten erst aus dem fertigen nativen Modell. Alle
ursprünglichen Relationsidentitäten und die bisherigen Ausgabe-/Provenienzprüfungen
bleiben erhalten. 12.079 Python- und 79 Rust-Tests, fmt/Clippy und installierter
Wheel-Smoke-Test bestehen. Vier reale Builds mit 32 Gewässern liefern 1.056
bytegleiche Dateien, identische Render-States und 383 gleiche Findings. Die
Record-Antworten/Dateien sinken frisch von 123.241.343 auf 15.417.256 Byte
(−87,49 %). Beide Cacheläufe verwenden alle Gewässer wieder. Laufzeit und RSS sind
Einzelmessungen; ein zusätzlicher Gesamtzeit-/Speichergewinn ist nicht statistisch
abgesichert. Nächste Grenzen bleiben GeoJSON-Geometrieübergabe und Python-
Modellrekonstruktion. Python-Referenz und geeignete Werkzeuge bleiben erhalten.


## Fortschreibung vom 20. Oktober: GeoJSON im nativen Batch (Schema 120)

Auf #500 (nun `main` 37b1ee6) baut der separate
[GeoJSON-Schritt](native-batch-geojson.md) auf. Der bestehende GeoJSON-Algorithmus
verarbeitet native Records vor Freigabe des Gewässerdatensatzes; die Datei erhält
Modellbindung und SHA-256 und durchläuft weiterhin die bisherigen Python-
Inhalts-/Provenienzprüfungen. 12.121 Python- und 79 Rust-Tests, fmt/Clippy und
installierter Wheel-Smoke-Test bestehen, darunter 42 neue GeoJSON-Prüfungen.
Python-Modellrekonstruktion, Lesen der kompakten Records und Prüfung des fertigen
GeoJSON bleiben erhalten. Die Produktionsstandards ändern sich nicht.

Die reale Abnahme umfasst vier Builds mit 32 Gewässern: 1.056 bytegleiche Dateien,
32 gleiche Render-States, 383 gleiche Findings und vollständige inkrementelle
Wiederverwendung. Frisch entfallen 32 Geometrieaufträge mit 10.419.111 Request-Bytes
und 32 Wurzelaufrufe. Die fertig erzeugten GeoJSON-Dateien (10.784.886 Byte) werden
weiter in Python geprüft; die kompakten Records bleiben bei 15.417.256 Byte. Die
Einzelmessungen belegen keinen statistisch abgesicherten Gesamtzeit-/Speichergewinn.
