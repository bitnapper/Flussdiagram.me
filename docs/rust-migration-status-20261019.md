# Migrationsstand am 19. Oktober 2026

Abgleich mit `main` d9152f2 nach #493. Dieser Überblick ergänzt den ursprünglichen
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
| Sitemap/robots.txt | Schema 115 lokal abgenommen: XML-Aufteilung und robots.txt nativ; HTML und URL-Aufbereitung bleiben Python. |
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

## Wesentliche verbleibende Python-Arbeit

* Eingabeauswahl, Cache-Lookups und die noch benötigten Validierungs-/Übernahmeadapter.
* Kopieren/Versionieren der Webressourcen und die gemeinsame Vorbereitung von SEO-Sortierung, Skalaren und URLs. HTML-Serialisierung und Sitemap/robots.txt sind nativ lokal abgenommen.
* Regional-/CLI-Orchestrierung, Cacheverwaltung, Metriken und Build-Berichte sowie
  die verbliebenen Python-Adapter und unabhängige Netzwerk-/Wikidata-Werkzeuge.
* Installation, Kommandozeilenkompatibilität und abschließende Abnahme des
  vollständigen nativen Arbeitsablaufs vor einer Standardumschaltung/Entfernung.

Sinnvolle nächste Grenzen sind die Website-/SEO-Erzeugung und danach die
zusammenhängende Orchestrierung. Neue Messergebnisse können diese Reihenfolge ändern. Die
fachlichen OSM-Regeln und das öffentliche Ausgabeformat sollen dabei unverändert
bleiben. Die Entfernung von Referenz/Fallback oder eine Produktionsumschaltung
bleibt eine eigene Entscheidung.

Der erste Website-Schritt für Sitemaps und robots.txt besteht 11.905 Python-Tests,
76 Rust-Tests und sechs weitere Builds mit je 608 bytegleichen Dateien. Er fügt
einen nativen RPC und einen kleinen Laufzeitaufwand hinzu; HTML-Seiten,
Unicode-Sortierung, URL-Aufbereitung und Webressourcen bleiben Python. Details:
[Native Sitemaps](sitemaps.md). Die HTML-Serialisierung ist inzwischen über Schema 116 lokal abgenommen.

Schema 116 für SEO-HTML besteht 11.988 Python- und 78 Rust-Tests sowie sechs weitere
Builds mit jeweils 608 bytegleichen Dateien. Die HTML-Phase hat einen kleinen
zusätzlichen Aufwand; eine Gesamtbeschleunigung wird daraus nicht abgeleitet.
[Native SEO-HTML-Erzeugung](seo-html.md) dokumentiert Vorbereitung, Grenzen und
Messungen. Als nächste Website-Grenze bleiben Kopieren/Versionieren der Ressourcen,
danach weitere gemeinsame Vorbereitung und Orchestrierung.
