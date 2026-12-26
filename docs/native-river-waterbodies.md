# Verbundene stehende Gewässer im direkten Rust-Build

Schema 127 unterstützt das optionale Feld `waterbodies` (Standard `false`).
Der Plan-Helfer setzt es mit `--waterbodies`; die Ausführung bleibt ein einzelner
Rust-Prozess. `--areas` ist davon unabhängig. Ältere Pläne ohne das neue Feld
behalten ihre bisherigen Dateien.

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input region.osm.pbf --river-id Q701512 \
  --output /absolute/output --plan /absolute/plan.json --areas --waterbodies
flussdiagramme-catalogue-geometry --build-rivers < /absolute/plan.json
```

## Daten und Ausgabe

Nach den Gewässerbatches verwendet Rust die noch gehaltene PBF-Quelle für die
bestehende Wasserflächen-Vorbereitung. Geometrie, Gruppierung, Flächen-/Uferlängen,
gerichtete Anschlüsse und radiale SVGs verwenden die vorhandenen nativen
Algorithmen. Die Veröffentlichung liest die bereits bestätigten River-JSON- und
GeoJSON-Dateien direkt. Python rekonstruiert keine Modelle oder Polygone.
Originaltags und die öffentliche Feldreihenfolge bleiben erhalten.

Maßgeblich sind ausschließlich die in diesem Auftrag erfolgreich veröffentlichten
oder wiederverwendeten Gewässer. Fehlgeschlagene und nicht angeforderte Gewässer
werden nicht über alte Dateien stillschweigend hinzugefügt. Die PBF-Auswahl folgt
den expliziten Filtern des Plans; beispielsweise benötigt ein ausschließlich mit
`landuse=reservoir` markiertes Objekt einen entsprechenden Importfilter.

Ein vollständiger Snapshot unter `waterbodies/` enthält:

* `ID/waterbody.json`, `ID/ID.geojson` und `ID/ID.svg` je verbundenem Gewässer;
* `index.json` mit Schema 1, erfolgreichen Gewässer-IDs, Manifest-Einträgen,
  Katalogfeatures und Geometriehinweisen;
* `.native-waterbodies-state.json` als privaten Cachezustand.

Die drei Gewässerdateien entsprechen dem bisherigen Veröffentlichungsformat.
Pro Wasserfläche wird standardmäßig ein eingebettetes SVG erzeugt. Der neue Index
enthält unter `entries` die bestehenden Manifest-Einträge für Wasserflächen und
unter `features` deren bestehende GeoJSON-Features. Seine Artefaktpfade beziehen
sich auf den Build-Ausgabeordner. Er dient der folgenden regionalen Integration;
der optionale [globale Daten-Snapshot](native-global-publication.md) übernimmt
diese Einträge in Manifest und Katalog samt Browserindex und Kacheln. Die
[Website-Finalisierung](native-website-finalization.md) ergänzt optional
den vollständigen Webbestand.

## Cache, Veröffentlichung und Fehler

Der Wasserflächen-Cache ist getrennt von den Gewässercheckpoints. Seine Signatur
bindet den nativen Buildkontext und die sortierte Auswahl erfolgreicher Gewässer
einschließlich ihrer drei Dateihashes. Das An-/Abschalten der Wasserflächen allein
invalidiert keine Gewässerdateien. Ein vollständiger Treffer prüft den Inhalt
sämtlicher Snapshotdateien und überspringt Vorbereitung und Veröffentlichung.
Zusätzliche, fehlende, beschädigte oder verlinkte Dateien erzwingen einen Ersatz.
Die aktuelle Dateigrenze gilt auch bei Treffern.

Neue Dateien werden vollständig im privaten Staging geschrieben und ihre Größen
und SHA-256 geprüft. Erst dann wird das gesamte Wasserflächenverzeichnis samt
Index und Cachezustand ersetzt. Der bisherige Snapshot liegt während des
Austauschs unter `.native-waterbodies-backup`. Beim nächsten Start unter der
Buildsperre wird ein fehlendes Ziel aus dem Backup wiederhergestellt; bei bereits
installiertem Ziel wird das Backup entfernt. Symlinks als Ziel oder Backup werden
abgewiesen. Die Wiederherstellung gilt für Prozessabbrüche und ist keine
Transaktion eines kompletten regionalen Webbestands.

Ein Fehler in der Vorbereitung oder Veröffentlichung beendet den Auftrag mit
Exit 1. Vorherige Wasserflächen und bestätigte Gewässercheckpoints bleiben
erhalten; der Auftrag bestätigt keinen neuen vollständigen Build. Die
Wiederaufnahme kann die bestätigten Gewässer wiederverwenden und die
Wasserflächen erneut erzeugen. Ein erfolgreicher Ersatz räumt veraltete
Wasserflächen aus der vorherigen Auswahl mit dem gesamten Snapshot weg.
Auch ein leerer Snapshot ist gültig. Ist `waterbodies` ausgeschaltet, bleiben
vorhandene Snapshots unangetastet; der Bericht meldet ausschließlich `enabled: false`.

Die Schätzung des vorbereiteten Wasserflächenplans wird gegen das verbleibende
Retained-Budget aus Quelle, Indizes und anderen gehaltenen Daten geprüft.
Die Rechnung berücksichtigt den Geometrieindex mit Schlüsseln und freien
Tabellenplätzen. Für temporär gespeicherte Daten zählt der größte Datensatz
sowie die größte Summe an Ersatzgeometrien eines einzelnen Gewässers.
Mehrere ungelöste Anschlüsse können diese Geometrien gleichzeitig halten.
Für dekodierte Daten und Befunde gilt der bisherige Faktor 16. Hinzu kommen
geschätzte 8 KiB je Gewässer für Manifest und Dateimetadaten. Die Prüfung
findet nach der Vorbereitung statt und begrenzt den Prozess-RSS nicht hart.
Der Gebietsindex wird vorher freigegeben. Alle abschließenden Retained-Zähler
müssen weiterhin null sein.

`build-report.json` ergänzt `waterbodies.enabled`, `cache_status`, `count`,
`geometry_findings`, die finalen `files`, `plan_estimated_bytes` und
`phase_seconds`. Bei Treffern sind Phasen leer und die aktuelle Planschätzung
null. Die Wasserflächen-Anzahl ist unabhängig von der bisherigen Gewässersumme.

Die [Website-Finalisierung](native-website-finalization.md) ist optional integriert.
Das installierbare native Standardprofil und die regionale Integration bleiben offen. Regionale CLI- und Backend-Standards werden
mit diesem Schritt nicht geändert.

## Abnahme

Geprüft sind 12.546 Python-Tests, 91 Rust-Tests, Rustfmt, Clippy mit
`-D warnings`, Release-Build und der Installationstest des Wheels. 471 gezielte
Python-Tests sind Teil der Gesamtsuite; darunter sind 87 neue Integrationsfälle.
Diese vergleichen Q-/R-/W-Gewässer, Seen, Teiche und explizit importierte
Reservoirs, Inseln, getrennte/gruppierte Flächen, Tangenten, unvollständige
Grenzen und Identitätskollisionen mit der bisherigen Python-Veröffentlichung.
Weitere Prüfungen betreffen unabhängige Cachetreffer, Erstaktivierung,
Dateischäden, Auswahlwechsel, beide Positionen des Austauschjournals, Symlinks,
Dateigrenzen, knappes gemeinsames Budget und Python-Kommandowächter.

Die reale Abnahme verwendet denselben fixierten Niedersachsen-PBF und dieselben
32 Gewässer wie die vorherige Gebietsabnahme:

| Lauf | Ergebnis |
| --- | --- |
| Gebietsangereicherter Basislauf | 96 Flussdateien bytegleich zur vorherigen Abnahme |
| Wasserflächen erstmals aktiviert | 32 Gewässertreffer; 120 Wasserflächen veröffentlicht |
| Vollständiger Trefferlauf | 32 Gewässertreffer und unveränderter Wasserflächen-Snapshot |
| Beschädigtes Wasserflächen-SVG | Snapshot wiederhergestellt; kein Flussmodell neu berechnet |

Alle 360 Wasserflächen-Dateien stimmen bytegenau mit dem unabhängigen Python-
Veröffentlichungsweg überein. Indexeinträge und Katalogfeatures sind ebenfalls
identisch. Die 185 Anschlüsse umfassen 53 Zuflüsse, 52 Abflüsse und 80 Anschlüsse
mit unbekannter Richtung. Es gibt keine Geometriehinweise in dieser Auswahl.
Alle 96 Flussdateien und 390 QA-Befunde (383 Modell-, 7 Structural QA) bleiben
über die weiteren Läufe unverändert. Die Reparatur stellt auch den Index
bytegenau wieder her. Alle abschließenden Retained-Zähler sind null.

478 Quell-/Testdateien wurden vor und nach jedem realen Lauf gegen den
Implementierungsstand geprüft. Der native Prozess lief mit fehlschlagenden
Python-Kommandowächtern. Diese funktionale Abnahme ist kein kontrollierter
Gesamtregions-Performance- oder RSS-Vergleich.

[Testnachweise](migration-proofs/native-river-waterbodies-validation-20261020.json),
[Originalpläne, Berichte und Dateihashes](migration-proofs/native-river-waterbodies-20261020.json)
und das [ausgeführte Skript](migration-proofs/native-river-waterbodies-20261020.py)
sind archiviert. Die Originalpläne/-berichte sind verlustfrei komprimiert und
per SHA-256 gebunden. Das Skript dokumentiert die damaligen absoluten
Laufzeitpfade. PBF, Werkzeuge und lokale Hilfsdateien werden aus den gebundenen
Eingaben und dem Git-Stand ergänzt.
