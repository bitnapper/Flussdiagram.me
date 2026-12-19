# Metadaten statt globaler Python-Geometrie

Aufbauend auf [Schema 109](retained-waterbody-preparation.md) berechnet Rust den
Wasserflächenplan aus der gehaltenen Quelle. Die Python-Prüfung benötigt dessen
OSM-Herkunft und ursprüngliche Tag-Reihenfolge, aber keine Knotenkoordinaten,
Way-Knotenlisten oder Relationsmember. Schema 110 exportiert diese kleinere
Provenienzansicht über die bestehende begrenzte NDJSON-Dateigrenze.

## Auswahl und Vertrag

`dataset_publication_file` akzeptiert weiterhin Schema 108 für vollständige
Adapterdaten. Schema 110 verlangt übereinstimmende äußere/innere Versionen und
eine leere `files`-Liste. Der Worker öffnet keine Flussmodelle. Die gemeinsame
konservative Auswahl von Schema 109 liefert die Kandidaten; nicht stehende
Ways und sämtliche Node-Datensätze werden aus dem Export entfernt. Alle
ausgewählten Wasserflächenrelationen bleiben erhalten, auch unvollständige oder
außerhalb liegende: Sie sichern Mitglieds-Way-Unterdrückung und Diagnosen ab.

Die Datei enthält OSM-Typ, ID und vollständige Tags in ursprünglicher Objektordnung.
Way-`nodes` und Relations-`members` sind explizit leer; die Ansicht ist ausschließlich
für die Provenienzprüfung vorgesehen. Die gespeicherten PBF-Tag-Key-Ausnahmen
erhalten die ursprüngliche Tag-Einfügereihenfolge. Es wird kein weiterer Index
gehalten; temporäre Auswahlvektoren und begrenzte Exportblöcke zählen zum Speicher.

Die bisherigen Grenzen bleiben bestehen: höchstens 4096 Objekte je Block,
Byte-Limit je Zeile, exklusiv neu angelegte Datei, Hash, Länge, Version, Quellkey,
Offset, Zähler und abschließendes EOF. Schema 110 weist zusätzlich Koordinaten,
gefüllte Topologie, Zusatzfelder und nichttextuelle Tags zurück. Nach einem Fehler
wird keine Teilansicht zurückgegeben. Native Schreibfehler entfernen die neue
Datei; bestehende Dateien bleiben unberührt. Der Python-Kontext räumt seine
temporäre Datei auch bei einer beschädigten Antwort auf.

Die Planprüfung bleibt unverändert: Sie prüft OSM-Typ/ID, vollständige Tags,
Rollen, Kontaktidentitäten, Reihenfolge, Geometrie und Zahlen gegen die separat
exportierte Quellenansicht beziehungsweise den Katalog. Sie stellt anschließend
die originale Tag-Reihenfolge wieder her. Schema 110 ersetzt diese Prüfung nicht
durch Vertrauen in die Planmetadaten.

## Integration und Lebensdauer

Die kleine Ansicht wird nur für eigene PBF-Quellen mit nativer Vorbereitung und
Rust-Wasserflächen verwendet, wenn keine Flächenzuordnung nötig ist oder diese
ihre Pfadkoordinaten direkt aus derselben gehaltenen Rust-Quelle auflöst.

Python-/Compare-Wasserflächen und unabhängige Flächenadapter erhalten weiter
Schema 108 mit vollständigen Koordinaten und Topologie. Das gilt auch für einen
vom Aufrufer gelieferten Python-Gebietsdatensatz bei `areas_backend='rust'`;
dieser Weg besitzt keinen vorab gehaltenen nativen Gebietsindex. Explizite
Backendauswahl wird nicht umgangen. Aufrufereigene Flussdatensätze und der
Python-Standardpfad behalten ihre bisherigen Wege.

Vorbereitung, Gebietsmetadaten, Quellenfreigabe und Veröffentlichung bleiben in
derselben Reihenfolge wie bei Schema 109. Die Provenienzansicht wird nach der
Gebietsphase freigegeben; der geprüfte Plan behält nur benötigte Tag-Dictionaries.
Quelle, Regional-/Gebietsindizes und Worker werden auch bei Fehlern aufgeräumt.

## Reproduzieren

Worker neu bauen:

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Das bestehende Messskript erfasst jetzt zusätzlich die Dateigröße und die
tatsächlichen Anfrage-/Antwortframes des Publikationsexports. Die Kontrolle
`--control-provenance` stellt ausschließlich den vollständigen Schema-108-Export
wieder her; Schema 109 und dessen frühe Vorbereitung bleiben auf beiden Seiten
gleich. `--control-transport` bleibt für die frühere Schema-54-Kontrolle verfügbar
und fordert ebenfalls die vollständige Ansicht an. Die Optionen schließen sich aus.

```sh
PYTHONPATH=src python scripts/check-retained-waterbody-run.py \
  --measurement /tmp/provenance-measurement.json \
  --pbf-input /data/niedersachsen-261015.osm.pbf --output /tmp/fresh-site \
  --osmium-command osmium --jobs 1 --layout-preset metro --fail-on-render-error \
  --model-backend native --regional-backend native --structural-qa-backend rust \
  --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --native-model-batch-size 4 --native-model-workers 2 --areas-backend rust --quiet \
  --wikidata-id Q1644 --wikidata-id Q701512 --wikidata-id Q89992007 \
  --wikidata-id Q316186 --wikidata-id Q3346 --wikidata-id Q562356 \
  --wikidata-id Q708857 --wikidata-id Q161051
```

Für die Kontrolle `--control-provenance` ergänzen, frischen Ausgabeordner und
neue Messdatei verwenden. Mindestens drei Paare mit wechselnder Reihenfolge
ausführen. Öffentliche Dateien einschließlich `.well-known/security.txt` byteweise
vergleichen; nur Basenames mit `.` oder `build-` ausschließen. Reports nach
Entfernen ausschließlich von `slowest_phase` vergleichen. Null wiederverwendete
Flüsse, keine Batchfehler, kein Speicherguard und vollständig freigegebener Zustand
vor Manifest und Shutdown sind Voraussetzungen.

Die endgültige Abnahme und ihre Messgrenzen stehen in
`migration-proofs/niedersachsen-publication-provenance-20261019.json`.

## Abnahme am 19. Oktober 2026

Der gepinnte Niedersachsen-Extrakt enthält 508.022.013 Bytes, SHA-256
`36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`.
Drei frische Läufe je Variante verwenden acht Flüsse, Batch 4 und zwei
Modellworker. Alle sechs liefern dieselben **608 öffentlichen Dateien**, ebenfalls
identisch zur bisherigen Schema-109-Abnahme. Die Wasserflächenpläne stimmen
überein; Reports sind nach Entfernen ausschließlich von `slowest_phase` gleich.
Kein Lauf verwendet Rendercache-Ergebnisse, meldet Batchfehler oder löst den
7-GiB-Speicherguard aus. Vor Manifest und Shutdown sind alle gehaltenen
Quellen-/Index-/JSON-Zähler null; alle Worker sind beendet.

| Messung, Median aus drei Läufen | Vollständige Ansicht (108) | Provenienz (110) |
| --- | ---: | ---: |
| Exportdatei, Bytes | 41.080.258 | 2.387.223 |
| Exportierte Nodes | 440.817 | 0 |
| Exportierte Ways | 29.293 | 27.227 |
| Exportierte Relationen | 1.558 | 1.558 |
| Dateiblöcke | 117 | 8 |
| Export und Python-Einlesen, s | 5,755 | 0,964 |
| Instrumentiertes `regional.main`, s | 162,478 | 130,393 |
| Abgetastete Prozessbaum-RSS-Spitze, Bytes | 4.133.990.400 | 4.126.740.480 |

Die Datei wird **94,1889 % kleiner**. Die Publikations-RPC-Frames betragen separat
8.162/357 Bytes Anfrage/Antwort für Schema 108 und 7.367/349 Bytes für Schema 110.
Die unveränderte Schema-109-Vorbereitung überträgt weiterhin 508.355/633.704 Bytes.
Diese Werte schließen andere Workeroperationen und andere Dateigrenzen aus.

Die Speicher-Spitze sinkt nicht wesentlich; der gehaltene PBF-Import und die
Modellphase bestimmen weiterhin den Spitzenbedarf. Auch die Python-Elternspitze
bleibt praktisch gleich (896,18/897,79 MiB). Die Laufzeiten streuen deutlich:
vollständige Ansicht 162,478/166,566/148,000 s, Provenienz
118,323/130,393/139,774 s. Der Vergleich isoliert den Exportumfang bei gleicher
früher Vorbereitung, begründet aber keine allgemeine Geschwindigkeitszusage und
keine präzise Zuordnung der gesamten Laufzeitdifferenz allein zum Dateieinlesen.

Validierung: 749 unterschiedliche gezielte Python-Fälle, davon 64 neue, sowie
alle 66 Rust-Tests bestanden. `cargo fmt --check` und
`cargo clippy --all-targets -- -D warnings` bestanden. Die vollständige Python-Suite
wurde nicht ausgeführt. Neue Fälle decken Kandidaten-/Planparität, Blockgrenzen,
PBF-Tag-Reihenfolge, beschädigte Dateien und Antworten, unabhängige Gebietsadapter,
native Gebietsquellen, Batchvarianten und Fehlerfreigabe beider Quellen ab.
