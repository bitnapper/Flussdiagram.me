# Direkter Import aus dem Anfragepuffer

Der gehaltene Dataset-Import liest sein Schema-82-Dataset direkt aus einer
geliehenen RawValue-Sicht auf den vorhandenen JSON-Anfragepuffer. Es entsteht
kein allgemeiner JSON-Value-Zwischenbaum und keine zweite Dataset-Zeichenkette.
Die Sicht lebt nur bis zur Ausführung dieser Anfrage; der gehaltene Datensatz
besitzt anschließend seine typisierten Daten unabhängig vom Anfragepuffer.

Die Hülle validiert weiterhin Framing, Operation und Anfrage-ID. Weil serde
bei intern markierten Enums Felder puffert, wird zuerst die Operationskennung
gelesen. Dataset-Importe werden danach separat mit geliehenem RawValue gelesen;
alle anderen Operationen verwenden weiterhin den vorhandenen strikten Decoder. Die strikte
Validierung von Datensatztypen, unbekannten Feldern, Koordinaten und IDs
erfolgt innerhalb der Importoperation. Dadurch erhält ein fehlerhaftes
Dataset weiterhin eine normale Fehlerantwort mit der richtigen ID und
beendet die Worker-Sitzung nicht. Zwei zusätzliche Regressionen prüfen
nichtganzzahlige Node-IDs und nichtobjektförmige Dataset-Werte: Alter Datensatz
und Zähler bleiben erhalten, nachfolgende Modellanfragen funktionieren.

Python sendet außerdem kompaktes JSON ohne überflüssige Trennleerzeichen.
Unicode, volle Fließkommapräzision, Objekt-/Mitgliedsreihenfolge, Bytegrenzen
und Fehler-/Timeoutbehandlung behalten ihren Vertrag. Es gibt kein neues
Dataset-Schema und keinen stillen Fallback.

40 Rust-Tests, Clippy für alle Targets mit `-D warnings` und rustfmt bestehen.
771 erweiterte Tests mit dem endgültigen Release-Worker bestehen (86,27 s):
alle Modellstufen, öffentliche Dataset-/PBF-APIs, CLI-/Regionalintegration,
Worker-Protokoll und gehaltene Hauptpfade. Die komplette Python-Suite wurde
für diese Transport-/Importänderung nicht erneut ausgeführt.

## Direkter Elbe-Importvergleich

Derselbe echte Elbe-Teildatensatz aus der geprüften Niedersachsen-PBF enthält
415.114 Knoten, 21.764 Ways und 879 Relationen. Bisherige und neue Version
wurden in frischen Sitzungen abwechselnd geprüft, ohne parallele Builds/Tests.
Vorher wird auch der bisherige Python-Transport mit Trennleerzeichen verwendet.

| Version | Erster Import | Zweiter Import | Anfragegröße |
| --- | ---: | ---: | ---: |
| Bisher | 1,772 s | 1,938 s | 36.222.768 Bytes |
| Direkt/kompakt | 1,395 s | 1,494 s | 32.237.890 Bytes |

Beide vollständigen Modelle des ersten Vergleichspaars stimmen in sämtlichen
Feldern mit Python überein. Python benötigt im selben Prozess einmal 3,71 s
für Graph und Modell. Die gemessenen nativen Modellstufen nach dem Import
benötigen 8,50 beziehungsweise 8,87 s; es wird kein allgemeiner Modellvorsprung
behauptet. Zwei Importpunkte pro Version sind keine breite statistische
Leistungsabnahme; eine eigene RSS-Messung dieses Vergleichs erfolgte nicht.

Die geschätzten dauerhaft gehaltenen Datensatzkapazitäten steigen von
47.985.699 auf 49.709.491 Bytes. Der direkte typisierte Parser erzeugt andere
Containerkapazitäten als der Umweg über JSON-Value. Die bestehende
kapazitätsabhängige Speicherabrechnung bleibt aktiv und kann bei sehr knappem
Budget entsprechend früher ablehnen. Ein Retained-RAM-Vorteil wird nicht
behauptet; der allgemeine JSON-Zwischenbaum entfällt trotzdem.

Der erste vollständige native Vergleich einschließlich Import benötigt in
beiden Versionen rund 10,27 s. Der isolierte Importgewinn ist deshalb kein
Nachweis eines allgemeinen vollständigen Modellgewinns.

## Regionaler PBF-Nachweis

Die identische Geofabrik-PBF `niedersachsen-261015.osm.pbf` wurde vor/nach
dem Lauf per SHA-256 bestätigt. Ein Worker, Metro-Layout, Elbe Q1644,
Oker Q701512 und Mühlengraben Q89992007: drei neu gebaute Diagramme, keine
Wiederverwendung, keine Fehler, 12.089 Kataloggewässer. Alle neun
Diagrammdateien (JSON/SVG/GeoJSON), Manifest, Gesamtkatalog und Web-Index
stimmen bytegenau mit den gesicherten Python-Prüfsummen überein.

Der neue Einzelwert beträgt 121,00 s CLI-Gesamtzeit und 5.658.427.392 Bytes
abgetastete Prozessbaum-RSS (5,27 GiB). Zuvor waren es 123,09 s und 5,28 GiB.
Die Lade-/Index-/Abschlusszeiten unterscheiden sich; eine allgemeine
Gesamtzeitverbesserung und ein wesentlicher RAM-Vorteil sind damit nicht
nachgewiesen. Die regionale Elbe-Importstufe benötigt 5,60 statt 6,16 s.
Python bleibt Standard; die historische Python-Baseline liegt bei 114,58 s
und 4,19 GiB.

Der PBF-Lauf und der direkte Vergleich erfolgten ohne parallele Builds/Tests
und ohne Schutzabbruch. RSS wurde alle 50 ms über den gesamten Regional-
Prozessbaum einschließlich Rust/osmium summiert; gemeinsame Seiten können
mehrfach zählen, kurze Spitzen fehlen. Drei Diagramme sind keine Abnahme
aller Katalogdiagramme. Die reine Datenaufnahme des Elbe-Teildatensatzes lief
neben Builds und ist ausdrücklich keine Leistungsmessung. Die anfängliche
fehlgeschlagene Implementierung ist von der abschließenden Validierung
ausgeschlossen; zusätzliche Raw-Import-Tests sichern deren Korrektur ab.

Quellstand `92864c6d5f6f18b6f5a77ddc6eabbdfddf5d3344`, Tree:
`defac82464e418accff585bc637a79b91de8752d`. Vollständige Mess-/Quell-/
Worker-/Eingabe-/Artefaktnachweise:
`migration-proofs/niedersachsen-direct-import-20261016.json`.
GitHub-CI ist auf Nutzerwunsch keine Abschlussbedingung; Python bleibt Standard.
