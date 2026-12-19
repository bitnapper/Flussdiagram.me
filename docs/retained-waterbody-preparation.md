# Stehende Gewässer aus der gehaltenen Quelle vorbereiten

Folgeschritt: [Schema 110](publication-provenance.md) ersetzt die hier noch
vollständige Python-Publikationsansicht für geeignete native Builds durch
eine reine Provenienzansicht. Der folgende Nachweis beschreibt Schema 109.

`dataset_waterbody_prepare` (Schema 109) berechnet den bisherigen Wasserflächenplan
direkt aus einer gehaltenen OSM-Quelle. Python überträgt Kataloggeometrien,
erfolgreiche Flussidentitäten sowie die bestehenden GEOS-/PROJ- und
Summationsverträge. Nodes, Ways, Relations und Modelldateien werden für diese
Operation nicht übertragen.

Die konservative Auswahl teilt ihre Implementierung mit dem Publikationsexport.
Sie erhält Quellreihenfolge, vollständige Relationsmetadaten zur Unterdrückung
von Mitgliedswegen, Flächenkandidaten, vollständige benötigte Mitgliedswege und
die beteiligten Flusswege. Zusätzliche Hauptpfadknoten aus Modelldateien werden
hier nicht benötigt. Die vorhandene native Vorbereitung berechnet anschließend
Geometrien, Messwerte und belegte Flusskontakte. Ihre Regeln ändern sich nicht.

Innerhalb des Workers entsteht eine vorübergehende typisierte Eingabe. Sie
klont Knotenwerte, Way-Knotenlisten, Tags und Relationsmitglieder der Auswahl;
dieser Speicher zählt zur Laufzeit und zum gemessenen RSS. Es entsteht kein
weiterer gehaltener Index und keine zusätzliche dauerhafte Budgetreservierung.
Die Quelle bleibt schreibgeschützt.

Die Antwort enthält Schema, Quellschlüssel und den vollständigen Plan. Python
prüft die Hülle und verwendet den bisherigen strikten Plandecoder einschließlich
OSM-Provenienz, Geometrien, Flussidentitäten und Metadatenreihenfolge. Die
vollständige Python-Publikationsansicht aus Schema 108 bleibt dafür zunächst
erforderlich. Ihr Dateiexport wird durch diese Änderung nicht entfernt.

## Regionaler Lebenszyklus

Die neue Operation gilt für den expliziten nativen PBF-Pfad mit eigener Quelle,
nativer Vorbereitung und Rust als Wasserflächen-Backend. Der Plan wird erstellt,
solange die Quelle bereits für die bisherige Finalisierung gehalten wird.
Danach schließen die bestehenden Gebietsabfragen ab; Quelle, Regionalindex
und Gebietsindex werden weiterhin vor Manifest und Website freigegeben.

Nach der Gebietszuordnung wird jetzt auch die Python-Publikationsansicht
freigegeben. Der validierte Wasserflächenplan hält die benötigten Tag-Dictionaries
selbst; Flussgeometrien kommen aus dem Quellkatalog. Die spätere Veröffentlichung
verwendet diesen Plan. Richtungsports lesen wie bisher die abschließend
angereicherten Flussartefakte. Der vorbereitende Katalog hält keine zusätzliche
dauerhafte Metadatenkopie.

`native_waterbody_preparation_seconds` misst die vorgezogene Vorbereitung. Die
spätere Phase `connected_waterbodies_seconds` umfasst dann Veröffentlichung und
Diagramme. Frühere Messungen, die beides in einer Phase erfassten, sind für diese
Einzelphasen nicht direkt vergleichbar.

Python, Compare sowie Aufrufe ohne geeignete eigene native Quelle verwenden
weiterhin den bisherigen Adapter. Compare berechnet seine Referenz aus dem
ursprünglichen Python-Datensatz. Ein expliziter Quellschlüssel verlangt Rust und
eine aufrufereigene Session. Es gibt keine implizite Wiederholung mit einem
anderen Backend. Fachliche Anfragefehler erhalten Quelle, Session und fremde
Cachewerte; defekte äußere Protokollframes behalten ihren bisherigen Abbruchvertrag.

Worker für Schema 109 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Prüfungen und Abnahme

685 relevante Python-Fälle, davon 74 neue, und alle 66 Rust-Tests, davon zwei
neue, bestehen. Rustfmt und Clippy `--all-targets -- -D warnings` sind grün.
Die vollständige Python-Suite wurde nicht ausgeführt.

Die Regression prüft Pläne gegen Schema 54 und Python, Q-/R-/W-Identitäten,
Tag-Reihenfolge, Inseln, geteilte Ringe, fehlende Mitglieder und Knoten,
Randberührungen, leere Auswahl und beschädigte Antworten. PBF-Tests vergleichen
vollständige öffentliche Dateien bei serieller und nativer paralleler
Modellberechnung. Fehler vor der Veröffentlichung und während der Veröffentlichung
geben gehaltene Quellen und Gebietsindizes frei. Weakrefs prüfen, dass die
Python-Publikationsansicht vor dem Manifest nicht mehr gehalten wird.

Der reale Nachweis steht in
`migration-proofs/niedersachsen-retained-waterbody-preparation-20261019.json`.
Er verwendet die gepinnte Datei `niedersachsen-261015.osm.pbf` mit SHA-256
`36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`.

Je Variante wurden drei frische Läufe mit Batch 4, zwei Modellworkern und
6.144 MiB nativem Budget ausgeführt, paarweise in wechselnder Reihenfolge.
Die Kontrollvariante verwendet am selben vorgezogenen Zeitpunkt den bisherigen
Schema-54-Adapter. Die Tabelle zeigt Mediane:

| Messwert | Adapterkontrolle | Schema 109 |
| --- | ---: | ---: |
| Vorbereitungsanfrage, Bytes | 30.942.493 | 508.355 |
| Vorbereitungsantwort, Bytes | 633.681 | 633.704 |
| Pipe-Verkehr der Vorbereitung, Bytes | 31.576.174 | 1.142.059 |
| Vorbereitungsphase, Sekunden | 2,512 | 1,378 |
| Instrumentierter Build-Aufruf, Sekunden | 81,747 | 81,164 |
| Abgetastetes Prozessbaum-Spitzen-RSS, GiB | 4,081 | 3,789 |

Der Pipe-Verkehr dieser Vorbereitung sinkt um **96,383 Prozent**. Die kleinere
Laufzeitdifferenz des Gesamtaufrufs begründet keine allgemeine Geschwindigkeitszusage.
Insbesondere verwenden beide Varianten dieselbe neue frühe Terminierung und
Freigabe der Python-Ansicht. Diese Mediane sind kein isolierter Vorher-/Nachher-
Nachweis gegen den früheren späten Publikationszeitpunkt.

Alle sechs Läufe liefern dieselben **608 öffentlichen Dateien** und denselben
kanonischen Wasserflächenplan. Die Dateien stimmen auch vollständig mit der
bisherigen Schema-108-Abnahme überein. Die fachlichen Buildberichte bleiben
nach Entfernen ausschließlich von `slowest_phase` identisch. Kein Lauf verwendet
Rendercache-Ergebnisse, meldet Batchfehler oder löst den Speicher-Guard aus.
Vor dem Manifest und vor dem Shutdown stehen alle gehaltenen Quellen-, Regional-,
Gebiets- und JSON-Zähler auf null; sämtliche Worker sind beendet.

Die endgültige Reihe schreibt nach `/tmp` und hinterlässt dort keine temporären
Stagingpfade. Vorläufige Arbeitsbereich-Läufe zeigten den bereits unter
[native-tile-cleanup.md](native-tile-cleanup.md) dokumentierten sporadischen
Bereinigungseffekt. Sie sind im Nachweis vermerkt und aus den finalen Medianen
ausgeschlossen. Der produktive Bereinigungspfad wurde nicht verändert.

`scripts/check-retained-waterbody-run.py` instrumentiert einen frischen Lauf.
Normale Regional-CLI-Argumente werden durchgereicht; `--measurement DATEI.json`
bestimmt die Messdatei. `--control-transport` ersetzt ausschließlich die neue
Operation durch den Schema-54-Adapter am selben vorgezogenen Zeitpunkt.
Dieser Vergleich isoliert die Datensatzübertragung und die native Eingabevorbereitung;
er vergleicht die frühere späte Terminierung nicht separat. Es werden ausschließlich
die tatsächlichen Request-/Responseframes der Wasserflächenvorbereitung gezählt.
Publikationsexport, Gebietsabfragen und andere Workeroperationen sind aus dieser
Wire-Messung ausgenommen.

Beispiel für einen einzelnen Abnahmelauf aus dem Repository-Hauptverzeichnis:

```sh
PYTHONPATH=src python scripts/check-retained-waterbody-run.py \
  --measurement retained-1.json \
  --pbf-input /pfad/niedersachsen-261015.osm.pbf --output /tmp/retained-1 \
  --osmium-command /pfad/osmium --jobs 1 --layout-preset metro \
  --fail-on-render-error --model-backend native --regional-backend native \
  --structural-qa-backend rust --areas-backend rust --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --native-model-batch-size 4 --native-model-workers 2 --quiet \
  --wikidata-id Q1644 --wikidata-id Q701512 --wikidata-id Q89992007 \
  --wikidata-id Q316186 --wikidata-id Q3346 --wikidata-id Q562356 \
  --wikidata-id Q708857 --wikidata-id Q161051
```

Für die Kontrolle `--control-transport` ergänzen. Je Variante drei Läufe mit
jeweils frischen Ausgabeordnern ausführen und die Reihenfolge paarweise wechseln.
Der gemessene Worker und alle Eingaben müssen zwischen den Läufen identisch sein.

Die Laufzeit beginnt beim Aufruf von `regional.main`; sie enthält die nativen
Prozessstarts, aber nicht Python-Start und vorgelagerte Modulimporte.
Das Sampling summiert nominell alle 50 ms das RSS des instrumentierten CLI-Prozesses und
seiner Kinder. Geteilte Seiten können mehrfach zählen. Physische Datenträger-I/O
und Dateicache werden nicht profiliert. Ein 7-GiB-Guard bricht einen übergroßen
Lauf ab. Die Messung ersetzt keine allgemeine Skalierungsaussage für andere Regionen.
