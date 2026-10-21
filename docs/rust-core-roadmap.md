# Produktiver Rust-Kern und bewusste Python-Werkzeuge

Beschlossene Zielpräzisierung vom 19. Oktober 2026 nach #494. Sie ersetzt das
bisherige pauschale Ziel einer vollständigen Ablösung von Python. Historische
Einzelabnahmen behalten ihre jeweilige Gültigkeit und Nachweisgrenze.

## Ziel und Grenze

Der produktive Offline-Ablauf von PBF über Auswahl, Graph und Hydrologie zu
Gewässermodell, GeoJSON, SVG, Manifest und Katalog soll zusammenhängend in Rust
laufen. Cache/Wiederaufnahme, Ressourcensteuerung, QA/Metadaten und betriebliche
Berichte gehören zu diesem Buildvertrag. Der Kern soll direkt aufrufbar sein,
ohne Python-Datenmodelle und ohne Python zur Auflösung nativer Bibliotheken.
Dünne kompatible Python-CLI-Wrapper sind möglich. osmium, GEOS und PROJ dürfen
bewährte native Abhängigkeiten bleiben; ihre Algorithmen werden nicht neu erfunden.

Python bleibt als unabhängige Referenz und Fallback und für Tests, Benchmarks,
Profiler, Datenbeschaffung (Wikidata/Overpass), Datenbereinigung, Audits,
Größenanalysen, Vorschauen und geeignete Verwaltungshelfer sinnvoll. Helfer
sollen den Kern aufrufen und Ergebnisse auswerten, nicht produktive Algorithmen
unbemerkt duplizieren. Shell/Makefile und JavaScript der Webseite bleiben passend.
Optionale Einzugsgebiets-/Höhenprofilwerkzeuge bleiben zunächst Python; ein
nachgewiesener rechenintensiver Teil kann später eine eigene native Grenze bilden.

## Aktueller Abschlussstand vom 21. Oktober 2026

Der zusammenhängende Rust-Kern, native Auswahl, Cache/Wiederaufnahme,
GEOS-/PROJ-Laufzeitprofil und die expliziten Make-/CLI-Einstiege sind implementiert.
Die [operative Abnahme](native-operational-build.md) ergänzt jetzt einen
kontrollierten Vergleich über zwölf Builds: 494 bytegleiche öffentliche Dateien,
27 erfolgreiche Gewässer und eine bekannte Zurückstellung auf dem vollständigen
Niedersachsen-PBF. Für diese feste Auswahl ist Rust im Median 2,69× beim
Neuaufbau und 5,13× inkrementell schneller als der reine Python-Referenzpfad.
Die Messgrenzen und RSS-Einschränkungen stehen im verlinkten Nachweis.

Der Vergleich deckte einen Fehler bei Links auf nicht ausgewählte Gewässer auf;
PR #519 korrigiert ihn und sichert Auswahl, Zurückstellungen und Cachewechsel
durch Regressionstests. Die vollständige Niedersachsen-Abnahme bleibt an ihr
damaliges Binary gebunden. Die anschließende Standardumschaltung setzt Rust für regionalen CLI und
Make/Buildscript/Upload als Standard; Python bleibt ausdrücklich auswählbar. Weitere pauschale Helper-Portierungen gehören nicht zum
Abschluss der vereinbarten Kernumstellung.

## Ausgangslage und Prioritäten vom 19. Oktober

Die folgenden Meilensteine dokumentieren die Entwicklung bis zu den unten
beschriebenen nativen Betriebseinstiegen; ihre damaligen nächsten Schritte
sind keine zusätzliche aktuelle Aufgabenliste.

PBF/Katalog, Graph/Hydrologie, Geometrie, Modell-/GeoJSON-/SVG-Schreiber, Kacheln,
Objektindex und zuletzt SEO-HTML/Sitemaps haben bereits native Implementierungen.
Die offene Kernarbeit liegt vor allem in der zusammenhängenden Steuerung und
verbliebenen Datensatzübergaben. Im vorbereiteten nativen Veröffentlichungspfad
entfällt seit Schema 124–126 die vollständige Python-Modellrekonstruktion;
Referenz-, Compare- und gewöhnliche Aufrufpfade bleiben erhalten. Python führt
weiterhin Cache-/Auftragskoordination aus. Die letzte Einzelmessung belegt keinen
zusätzlichen Laufzeitgewinn durch die kompaktere Modellübergabe. Deshalb folgt
die [dauerhafte Auswertung der nativen Modellphasen](native-model-phase-profile.md),
bevor die nächste Rechengrenze geändert wird.

Die anschließende Diagnose identifiziert wiederholte Untergrundaufbereitung der
Seitenäste als größten Teil des Astaufbaus. Die
[native Untergrundvorbereitung](native-underground-preparation.md) ersetzt diese
Wiederholung durch einen lokalen Index je Gewässer; der kontrollierte Vergleich
verwendet denselben Worker für Standard und Aufbereitung je Abfrage.

| Priorität | Schritt | Abnahme |
| --- | --- | --- |
| 1 | Größere reale Auswahl, frischer Ausgabecache und inkrementelle Wiederholung profilieren | PBF-/Code-/Binary-Hashes, Auswahl, Zeit/Prozessbaum-RSS, RPC-Mengen und Phasen; Grenzen offenlegen |
| 2 | Gemessene Datensatz-/Modellrundreisen und wiederholte Serialisierung abbauen | Gleiche Ausgaben, QA, Cache-/Fehlerregeln; Gesamtwirkung und Zusatzspeicher messen |
| 3 | Vorhandene Rust-Stufen zu einem nativen Buildauftrag verbinden | Auswahl, begrenzte Parallelität, Cache, Freigabe bei Fehlern, betriebliche Reports |
| 4 | Eigenständigen Einstieg und native Laufzeitinstallation abschließen | Bestehende CLI-Verträge, Installation, frische/inkrementelle Builds ohne Python im Kern |
| Zurückgestellt | Webressourcen kopieren/versionieren, kleine Hilfsserializer, pauschale Helper-Portierungen | Nur vorziehen, wenn Messung oder Betriebsvertrag das begründet |

Die Anzahl verbleibender Python-Dateien ist kein Fortschrittsmaß. SEO und
Sitemaps sind inzwischen nativ verfügbar, erhöhten aber ihre kleinen Phasenzeiten.
Es folgen keine weiteren Sprachwechsel kleiner Nebenarbeiten allein der
Vollständigkeit halber. Eine größere Umstellung kann einen notwendigen nativen
Buildvertrag schließen; ihr Performance-/Speichereffekt muss trotzdem offen sein.

## Mess- und Freigaberegeln

* Zuerst den aktuellen Ablauf messen, dann eine konkrete Grenze ändern. Keine
  Gesamtbeschleunigung aus Pipe-Bytes, isolierten Rust-Zeiten oder kleinen
  HTML-/Sitemap-Phasen ableiten.
* Einen frischen **Ausgabecache** und einen expliziten `--incremental`-Folgelauf
  unterscheiden. Das ist kein erzwungen kalter Betriebssystem-Dateicache.
* Dieselben PBFs, Auswahl, Parameter, Binärdateien und Ressourcen verwenden.
  Profilerläufe separat kennzeichnen: cProfile-Zeiten sind keine unverfälschten
  Performancewerte. RPC-Wartezeit enthält Rust-Rechnung und Transport und darf
  nicht pauschal Python angelastet werden.
* Gesamtzeit, Phasen, Übertragungsmengen, Prozessbaum-Speicher und Cachetreffer
  erfassen. Abgetasteter RSS ist keine exakte Heapmessung; geteilte Seiten können
  mehrfach zählen. Native CPU-Hotspots benötigen bei Bedarf zusätzlich einen
  nativen Profiler.
* Größere gemischte Stichproben ergänzen die vorhandene Acht-Gewässer-Parität.
  Sie ersetzen keine vollständige Harz-/Deutschland-Abnahme. Fehler, explizite
  Zurückstellungen und unvollständige Geometrien werden nicht still entfernt.
* Öffentliche Artefakte, fachliche Berichte und Cacheverhalten erhalten;
  Fehler-/Ressourcenfreigaben und passende Tests/Installation prüfen.
  Python-Fallback und Standard bleiben bis zur gesonderten Abnahme unverändert.

Jeder geschlossene Schritt erhält einen eigenen prüfbaren PR. Es gibt weder
Auto-Merge noch eine Produktionsumschaltung im Rahmen dieser Zielpräzisierung.

## Erste Messung und festgelegte nächste Grenze

Die [32-Gewässer-Profilierung](native-core-profile.md) ist abgeschlossen: sieben
bytegleiche Builds, davon drei frische/inkrementelle Paare und ein separater
Python-Profillauf. Trotz 32 Cachetreffern bleiben vollständige Datensatzexports
und Python-Fingerprints erhalten. Deshalb folgt als nächster Kernschritt die
native Auswahl-/Fingerprint-/Cachevorbereitung vor Python-Materialisierung;
anschließend werden QA und Veröffentlichung stärker an die gehaltene Quelle
gebunden. Ein tatsächlicher Performancegewinn ist erst nach Umsetzung und
kontrolliertem Vergleich nachgewiesen. Keine Webressourcen-Portierung dazwischen.

## Cachevorbereitung auf der nativen Quelle

Der erste Schritt zum Abbau der gemessenen Datensatzrundreisen ist
[Schema 117: native Cachevorbereitung](native-cache-preparation.md).
Gültige Treffer werden vor Export und Python-Materialisierung entschieden.
Die Veröffentlichung von Fehltreffern bleibt der nächste Übergabepunkt.

Der kontrollierte 32-Gewässer-Vergleich über zwölf Builds belegt für diese Auswahl
11,25 % weniger Zeit bei frischer Ausgabe und 27,55 % inkrementell, mit identischen
1.056 öffentlichen Dateien und Cache-States. Inkrementell ist kein Speichergewinn
belegt. Fehltreffer exportieren weiterhin ihre Datensätze; QA/Veröffentlichung auf
gehaltenen Daten hat deshalb Vorrang vor weiteren kleinen Helper-Portierungen.
Messaufbau und Grenzen stehen in der verlinkten Abnahme.

## QA vor Freigabe des Batch-Datensatzes

[Schema 118](native-batch-qa.md) beseitigt die erneute vollständige
Python→Rust-Datensatzübergabe für Modell-QA. Der allgemeine Export für die
verbleibenden Veröffentlichungsadapter und die Python-Modellrekonstruktion
bleiben die anschließende Kernarbeit.

Die [reale Schema-118-Abnahme](native-batch-qa.md#reale-abnahme-32-gewässer-vier-builds)
belegt über vier Builds 1.056 bytegleiche Dateien, 32 gleiche Render-States und
37.786.851 entfallene QA-Request-Bytes im frischen Lauf. Wegen nur eines Paars je
Variante und Schwankungen auch unveränderter Phasen wird daraus kein zusätzlicher
Gesamtzeit-/Speichergewinn abgeleitet. Als nächste Grenze bleiben die übrigen
Veröffentlichungsadapter auf der gehaltenen Quelle und dem gehaltenen Modell.

## Modellabhängige Veröffentlichungs-Records

[Schema 119](compact-native-publication-records.md) ersetzt den vollständigen
Gewässerexport vor dem Modellbatch durch die aus dem fertigen Modell abgeleiteten
Geometrie- und Metadatenabhängigkeiten. Bestehende Ausgabe-/Provenienzprüfungen und
sämtliche Relationsidentitäten bleiben erhalten. Die nächsten Grenzen sind die
GeoJSON-Geometrieübergabe an Rust und die verbleibende Python-Modellrekonstruktion.

Die reale Abnahme über vier Builds belegt für 32 Gewässer 1.056 bytegleiche Dateien
und 32 identische Render-States. Die übergebenen Record-Antworten/Dateien sinken
von 123.241.343 auf 15.417.256 Byte (−87,49 %); neue Dateibytes sind mitgerechnet.
Beide inkrementellen Läufe verwenden alle Gewässer wieder. Die Einzelmessungen
belegen keinen statistisch abgesicherten zusätzlichen Gesamtzeit-/Speichergewinn.


## GeoJSON auf dem gehaltenen nativen Datensatz

[Schema 120](native-batch-geojson.md) erzeugt GeoJSON vor Freigabe des Batch-
Datensatzes direkt aus nativen Records. Der bisherige Geometrieauftrag aus Python
und der separate Wurzelaufruf entfallen. Die bestehenden Datei-/Inhalts-/Provenienz-
prüfungen und Compare bleiben erhalten. Kompakte Records und fertiges GeoJSON
werden weiterhin in Python gelesen; die nächste größere Grenze bleibt die
Python-Modellrekonstruktion und die zusammenhängende native Veröffentlichungssteuerung.

Die reale Schema-120-Abnahme über vier Builds belegt 1.056 bytegleiche Dateien,
32 gleiche Render-States und 383 gleiche Findings. 32 Geometrieaufträge mit
10.419.111 Request-Bytes und 32 Wurzelaufrufe entfallen frisch. Die 15.417.256 Byte
kompakten Records sowie das Lesen und Prüfen des fertigen GeoJSON bleiben erhalten.
Die Zeit-/RSS-Einzelmessungen belegen keinen zusätzlichen allgemeinen Performance-
oder Speichergewinn; frisch liegt der gemessene RSS leicht höher.


## Metadatenindizes im nativen Seitennetz

Die [Seitennetz-Abnahme](native-side-metadata-preparation.md) isoliert die wiederholte
Aufbereitung unveränderter Metadatenindizes. Ein lokaler Kontext pro Gewässer
ersetzt die erneute Vorbereitung je Pfadgruppe. Gruppenabhängige Auswahl und
Kanalorientierung bleiben erhalten. Die kontrollierte Messung verwendet dasselbe
Binary für beide Varianten und umfasst frische und inkrementelle Läufe.


## Zusammenhängender nativer Gewässer-Build

[Schema 127: direkter Rust-Auftrag](native-river-build.md) verbindet jetzt PBF-
Import, Verknüpfungen, Index, QA, begrenzte Modellbatches und JSON/GeoJSON/SVG-
Dateien ohne Python-Steuerung zwischen den Stufen. Ein expliziter Plan übernimmt
zunächst die bestehenden Regel-, Layout- und Laufzeitverträge aus einem Python-
Vorbereitungsschritt. Die regionale CLI bleibt unverändert.

Die [native Cache-/Wiederaufnahme](native-river-cache.md) ist integriert: Inhalte
und Ausgaben werden in Rust geprüft; bestätigte Gewässer überstehen einen
Prozessabbruch. Die optionale [Gebietszuordnung](native-river-areas.md) ergänzt
Hauptlauf- und Abzweigmetadaten vor dem Gewässercheckpoint. Der optionale
[globale Daten-Snapshot](native-global-publication.md) integriert Manifest,
Gesamtkatalog, Browserindex und Kacheln. Die optionale
[Website-Finalisierung](native-website-finalization.md) integriert Webressourcen,
Objektindex, HTML/SEO und Sitemaps im selben Snapshot. Der optionale [Wasserflächen-Snapshot](native-river-waterbodies.md)
veröffentlicht verbundene stehende Gewässer einschließlich radialer SVGs in Rust.
Das installierbare native Standardprofil ist vorhanden; die operative
Standardumschaltung und abschließende regionale Abnahme bleiben offen. Einzelne Performance-Hotspots werden dafür
nicht mehr als vorgeschaltete Abschlussbedingung behandelt.


## Eingebettetes natives Standardprofil

Der [native Einstieg](native-runtime-profile.md) stellt Regeln, Unicode, Layouts
und CSS im installierten Binary bereit. Eine explizite Hostkonfiguration bindet
GEOS und PROJ; die bestehenden ABI-Wrapper prüfen ihre Versionen. Planvorbereitung
und direkte Ausführung einschließlich Website benötigen kein Python. Exporter
und Paritätstests bleiben bewusst Python. Die [regionale Auswahl](native-regional-selection.md)
ermittelt Q-/R-/W-Ziele mit optionaler Linien-/Gebietsprüfung direkt auf der
gehaltenen PBF-Quelle. Der [Rust-Modus im regionalen Standardaufruf](native-regional-cli.md)
übernimmt jetzt Review-State und automatische Threadwahl. Operative Standard-
umschaltung, vollständige regionale Betriebsabnahme und kontrollierter
Gesamtzeit-/Speichervergleich bleiben abschließende Arbeit.


## Operative Einbindung

Die [operativen Einstiegspunkte](native-operational-build.md) erlauben jetzt
`BUILD_ENGINE=rust` für Make und Buildscript. Uploads verwenden dann ausschließlich
`OUTPUT/site/`; offizielle Catchments bleiben ein separater Python-Nachlauf.
Die [vollständige Niedersachsen-Abnahme](native-full-region.md) prüft die
ungefilterte Auswahl, Cache-Wiederverwendung und Reparatur des Webindex.
Ihr maschineller Abschlussstatus ist maßgeblich; ein Fortschrittscheckpoint
ist keine Abnahme. Der kontrollierte Gesamtzeit-/Speichervergleich ist für die festgelegte
28-Ziele-Auswahl abgeschlossen. Die Standardumschaltung ist anschließend umgesetzt; die lokale native
Laufzeitkonfiguration bleibt Voraussetzung jeder Installation.
