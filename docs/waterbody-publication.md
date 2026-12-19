# Wasserflächen in einem nativen Auftrag veröffentlichen

Schema 111 (`--waterbody-publication`) übernimmt die Veröffentlichung nach der
geprüften Wasserflächenvorbereitung. Rust liest die fertigen Flussmodelle und
GeoJSON-Dateien und verwendet die bestehenden Anschluss- und Radialfunktionen.
Es schreibt Modelle, GeoJSON, eingebettete beziehungsweise Standalone-SVGs sowie
Manifest und Katalog in einen privaten Ausgabebaum.

Python sendet den geprüften Plan, Manifest und Katalog jeweils einmal als
geordneten JSON-Text. Flussmodelle und Fluss-GeoJSON werden in dieser Phase weder
in Python geöffnet noch erneut über die Pipe übertragen. PBF-Quelle und
Regional-/Gebietsindizes sind bereits freigegeben. Ein weiterer gehaltener Index
oder Cache entsteht nicht.

## Verträge und Übernahme

Die fachlichen Anschluss-, QA-, Ersatzgeometrie- und Renderregeln bleiben in
ihren bestehenden Funktionen. Fehlende oder syntaktisch beschädigte Flussdateien
führen zum bisherigen Anschluss ohne Richtungsbeleg. Die See-Geometrie liefert
keinen erfundenen Flusshauptpfad. Pfade werden einschließlich Symlinks aufgelöst
und gegen die Ausgabe geprüft. IDs bleiben Q-/R-/W-Kennungen.

Ein-/Ausgabebytes sind je Datei begrenzt. Ungültiges UTF-8 sowie für den endlichen
nativen Transport ungeeignete Zahlen oder Unicode-Werte bleiben Fehler. Eine
solche Modelldatei wird wie bisher verworfen, falls die zugehörige GeoJSON-Datei
ohnehin fehlt. Der geordnete JSON-Baum des bisherigen Gebietsdatei-Schreibers
erhält Feld- und Tag-Reihenfolge, unbekannte Erweiterungen, große Integer und
Python-Zahlenschreibung. Seine Methoden sind dafür intern auch hier zugänglich;
die Gebietsfunktion ändert ihr Verhalten nicht.

Der private Stagingordner muss leer sein und unterhalb der Ausgabe liegen. Rust
schreibt exklusiv neu in einen inneren temporären Baum. Erst nach vollständiger
Berechnung wird dieser als `result` freigegeben. Fehler entfernen den inneren
Baum; öffentliche Dateien bleiben bis zur Prüfung unberührt.

Die Antwort enthält Anzahl, geordnete Dateiliste mit Länge und SHA-256,
Diagrammdaten und veraltete Standalone-Pfade. Python prüft vor der ersten
öffentlichen Änderung:

1. IDs, Dateinamen, Anzahl, Reihenfolge, Byte-Grenzen, Hashes und Dateimenge.
2. Anschlüsse mit demselben Decoder wie zuvor, einschließlich Richtung, Beleg,
   Primärabfluss und endlicher Koordinaten.
3. Modell/GeoJSON bytegenau gegen Plan plus geprüfte Diagrammdaten und die
   globalen Indizes gegen unabhängig gebildete Erwartungen.
4. SVG-XML, Identität, Links, Embedded-Modus und Abmessungen mit der bisherigen
   Radialprüfung.

Danach werden Dateien einzeln atomar übernommen, Daten vor den globalen Indizes;
veraltete Standalone-SVGs werden anschließend entfernt. Erst nach erfolgreicher
Übernahme ändern sich Modelle, Manifest und Katalog im Python-Aufrufer. Vorhandene
Listenidentitäten bleiben erhalten. Der äußere Kontext entfernt Staging auch bei
beschädigten Antworten. Ein Dateisystemfehler während der Übernahmen ist keine
Transaktion über sämtliche Dateien: erfolgreich umbenannte Dateien werden nicht
zurückgerollt. Berechnungs-, Protokoll- und Validierungsfehler übernehmen dagegen
keine öffentliche Datei.

Der explizite Rust-Pfad verwendet den gemeinsamen Auftrag. Python und Compare
behalten die Referenzschleife. Das separate Aktualisieren eines fertigen Builds
bleibt eigenständig. Vorbereitung (109), Provenienzexport (110) und deren
Freigabezeitpunkte bleiben an ihren bisherigen Grenzen.

## Reproduzieren

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
PYTHONPATH=src python scripts/check-waterbody-publication.py \
  --pbf-input /data/niedersachsen-261015.osm.pbf \
  --osmium-command /usr/bin/osmium \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Das Skript prüft den gepinnten PBF-Hash und erzeugt drei frische Paare mit
wechselnder Reihenfolge. Die Kontrolle verwendet die bisherige native Schleife
mit demselben Worker, derselben Schema-109-Vorbereitung und demselben Schema-110-
Export. Einzellauf: `scripts/check-retained-waterbody-run.py --measurement DATEI`
mit den normalen Regional-CLI-Optionen; `--control-publication` aktiviert die
Kontrolle. Native Modell-Batches bleiben in beiden Varianten bei vier Flüssen
und zwei Modellworkern, `--jobs 1`, Layout `metro`.

`publication_rpc_frames` zählt die tatsächlichen Anfrage-/Antwortframes der
Wasserflächenphase einschließlich abschließender Manifest-/Katalog-Schreiber.
Andere Workerphasen und Dateiverkehr sind davon getrennt. Alle öffentlichen
Dateien einschließlich `.well-known/security.txt` müssen mit der bisherigen
Abnahme übereinstimmen. Nur Basenames mit `.` oder `build-` sind ausgenommen.
Reports werden ausschließlich um `slowest_phase` bereinigt. Rendercache-Treffer,
Batchfehler, Guard-Eingriffe, Stagingreste oder gehaltene Zustände vor Manifest
beziehungsweise Shutdown sind Fehler.

Die Zeit umfasst `regional.main` einschließlich Rust-/osmium-Starts, ohne Python-
Startzeit und vorgelagerte Importe. Das nominelle 50-ms-RSS-Sampling summiert den
Prozessbaum; geteilte Seiten können mehrfach zählen. Physische I/O und Dateicache
werden nicht profiliert. Frische `/tmp`-Ausgaben folgen der bisherigen Diagnose
unter `native-tile-cleanup.md`. Messwerte gelten für diese Auswahl und Maschine.

Nachweis: `migration-proofs/niedersachsen-waterbody-publication-20261019.json`.

## Abnahme am 19. Oktober 2026

Der gepinnte Niedersachsen-Extrakt umfasst 508.022.013 Bytes, SHA-256
`36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`.
Alle sechs frischen Läufe liefern dieselben **608 öffentlichen Dateien**, auch
identisch zur bisherigen Schema-110-Abnahme. Vorbereitungspläne stimmen überein;
Reports sind nach Entfernen ausschließlich von `slowest_phase` gleich. Es gibt
keine wiederverwendeten Flüsse, Batchfehler, Guard-Eingriffe oder Stagingreste.
Vor Manifest und Shutdown sind alle gehaltenen Quellen-/Index-/JSON-Zähler null;
sämtliche Worker sind beendet.

| Messung, Median aus drei Läufen | Bisherige native Schleife | Gemeinsamer Auftrag |
| --- | ---: | ---: |
| Veröffentlichungs-RPCs | 130 | 1 |
| Anfrageframes, Bytes | 77.641.645 | 24.098.328 |
| Antwortframes, Bytes | 28.131 | 31.841 |
| Pipe gesamt, Bytes | 77.669.776 | 24.130.169 |
| Wasserflächenphase, s | 5,763 | 3,902 |
| Instrumentiertes `regional.main`, s | 88,958 | 83,974 |
| Prozessbaum-RSS-Spitze, Bytes | 4.133.216.256 | 4.067.123.200 |

Der Pipe-Verkehr dieser Phase sinkt um **68,93 %**. Dateiverkehr sowie andere
Workerphasen sind darin nicht enthalten. Vorbereitung und Provenienzexport
bleiben separat erfasst. Die gehaltene Quellen-/Modellphase bestimmt weiterhin
den Spitzenbedarf; die kleine RSS-Differenz begründet keine Speicherzusage für
andere Regionen. Gesamtzeiten streuen: Kontrolle 88,958/85,697/90,788 s,
gemeinsamer Auftrag 80,545/83,974/87,806 s. Aus den Gesamtzeiten folgt keine
allgemeine Geschwindigkeitszusage oder exakte Zuordnung der gesamten Differenz
allein zur Veröffentlichungsgrenze.

1.044 unterschiedliche gezielte Python-Fälle, darunter 113 neue, und alle
69 Rust-Tests, darunter drei neue, sind bestanden. `cargo fmt --check` und
`cargo clippy --all-targets -- -D warnings` sind bestanden. Die vollständige
Python-Suite wurde nicht ausgeführt. Die neuen Fälle prüfen Python-/Alt-Rust-
Byteparität, verschiedene Artefaktzustände, Zahlen-/Tag-Reihenfolge, Standalone-
Ausgabe, direkte Rust-Dateilesung sowie manipulierte Antworten und Dateien.
Die geprüften Berechnungs-, Protokoll- und Validierungsfehler übernehmen keine
öffentlichen Dateien und verändern keinen Aufruferzustand.
