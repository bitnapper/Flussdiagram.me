# GeoJSON aus dem gehaltenen Batch-Modell

Für den Dateiexport nutzt die Publikation inzwischen die
[Dateibestätigung mit Schema 92](native-geojson-file-ack.md). Schema 91 bleibt
für In-Memory-Ergebnisse und direkte Aufrufe mit vollständiger Antwort erhalten.

Schema 91 (`model_geojson`) erzeugt GeoJSON für die Publikation fertiger nativer
Batch-Modelle direkt aus dem gehaltenen `{graph, model}`-Ergebnis. Python überträgt
weiterhin die genaue OSM-Publikationsauswahl mit Koordinaten, Ways, benötigten
Tags und Relationsmitgliedern sowie gegebenenfalls den temporären Ausgabepfad.
Die Modellfelder werden für diesen Aufruf nicht erneut aus Python serialisiert.

Die native Projektion übernimmt nur die Felder der bisherigen Schema-47-/50-
GeoJSON-Anfrage. Sie erhält Ereignisse, Labels, Objektidentitäten, Quellzweige,
Seitennetzrouten und genau eine Ebene von Seitenzuflüssen. Tiefere Kindereignisse
und -routen bleiben wie beim bisherigen Python-Adapter ausgeschlossen. R-/W-
Identitäten verwenden die öffentliche `river_id`, wenn `wikidata_id` null ist.
Feature-Erzeugung und geordneter Serializer bleiben gemeinsam genutzt.

Python prüft weiterhin Antwortformat, Hauptlaufidentität, Bounds,
Hauptlaufreihenfolge und Koordinatenherkunft und stellt die bisherige
Feldreihenfolge wieder her. Der Vergleichsmodus prüft die vollständige Struktur
gegen die Python-Geometrie und die erwarteten Dateibytes.
Rust schreibt ausschließlich auf den übergebenen temporären Pfad; der bestehende
Adapter ersetzt die Zieldatei erst nach erfolgreicher Antwortprüfung und Vergleich.
Fehler lassen die bisherige Zieldatei bestehen und entfernen das Staging-Verzeichnis.

Der lesende Aufruf erzeugt keine Halteschlüssel und verändert Besitzer oder
Budgetbuchung des Modells nicht. Identität, Schema und Ergebnishülle werden vor
Geometrieberechnung oder Dateischreiben geprüft. Der In-Memory-Adapter nutzt ihn
automatisch, wenn ein gehaltenes Modell vorhanden ist; der Dateiadapter verwendet
Schema 92. Python-GeoJSON, freie
Modelle sowie Schema 47/50 bleiben erhalten. Ein fachlich nachträglich verändertes
Python-Modell muss über den freien Aufruf exportiert werden. Alte Worker ohne
Schema 91 liefern einen Fehler, ohne stillen Fallback.

Das vollständige Modell wird für andere Ausgabeadapter weiter über Schema 87
nach Python übertragen. OSM-Geometriedaten werden für GeoJSON weiter übertragen;
der vollständige Graph bleibt bis zum regulären Drop im Worker. Dieser Schritt
ersetzt nicht die übrigen Publikationsadapter und senkt nicht das Haltebudget.

## Validierung

`tests/test_retained_model_geojson.py` vergleicht alle synthetischen GeoJSON-
Regelfälle, eingefrorene Modelle aus seriellen und parallelen Batches, Unicode,
R-/W-Identitäten, vorzeichenbehaftete Null, verschachtelte Seitenzuflüsse,
Routen, Geometrie-/Label- und Dateibyteparität. Zusätzlich werden echte
Anfrageframes, Besitz/Budget bei Fehlern, Pipeline-Routing sowie Erhalt einer
vorhandenen Zieldatei nach Geometrie-, Antwort- und Vergleichsfehlern geprüft.

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```


### Reale Abnahme vom 17. Oktober 2026

Zwei frische Builds für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine verwenden dieselbe gepinnte Niedersachsen-PBF, denselben Quellstand
und dasselbe Release-Binary. Je vier Flüsse pro Batch, zwei native Modellthreads,
ein Python-Buildjob, keine nebenläufigen Tests oder Builds. Der kontrollierte
Referenzlauf entfernt nur den gehaltenen Modellschlüssel am GeoJSON-Dateiadapter
und verwendet dadurch weiterhin Schema 50. Kompakte Publikationsansicht,
gehaltene QA und Metadaten-Rollenplan sind in beiden Läufen gleich.

| Messgröße | Freier GeoJSON-Aufruf | Gehaltenes Modell |
| --- | ---: | ---: |
| GeoJSON-Anfrageframes | 61.328.735 Byte | 60.897.766 Byte |
| GeoJSON-Antwortframes | 6.576.420 Byte | 6.576.204 Byte |
| Anfrage und Antwort zusammen | 67.905.155 Byte | 67.473.970 Byte |
| CLI-Wallzeit | 104,687 s | 102,218 s |
| Summe Datenexport-Phasen, inkl. Modell-JSON | 5,242 s | 3,279 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,453 GiB | 4,455 GiB |
| Öffentliche Dateien | 608 | 608 |

Die tatsächlichen GeoJSON-Frames einschließlich Hülle und Zeilenende sinken
in beiden Richtungen zusammen um **431.185 Byte / 0,635 %**.
Die Anfragen allein sinken um 0,703 %; jeder Fluss hat
kleinere Anfragen und insgesamt weniger GeoJSON-Framebytes. OSM-Geometriedaten
bleiben in diesen Anfragen enthalten. Gemessen wird nur GeoJSON, nicht der
gesamte IPC-Verkehr. Ein einzelnes Messpaar belegt keinen allgemeinen
Geschwindigkeits- oder Skalierungsgewinn.

Alle 608 öffentlichen Dateien stimmen zwischen den Läufen und mit dem vorherigen
Rollenplannachweis bytegenau überein. Die Buildberichte sind nach Entfernung
lediglich von `slowest_phase` gleich. Beide Läufe veröffentlichen acht Flüsse ohne
Cachetreffer, Batchfehler, Speicherwächter-Eingriff, übriggebliebene
Staging-Verzeichnisse oder Worker. Je ein Rust-Prozess, vier Modellthreadstarts
und höchstens zwei aktive Modellworker. RSS wird alle 50 ms abgetastet und kann
gemeinsame Speicherseiten mehrfach zählen. Die Abnahme gilt für acht Flüsse,
nicht für den gesamten Katalog oder Deutschland.

Validierung: **1.383 verschiedene Python-Prüffälle** (723 gezielt, 660 weitere),
**63 Rust-Tests**, `cargo fmt --check` und Clippy `--all-targets -- -D warnings`
bestanden. Die komplette Python-Suite wurde nicht ausgeführt. Der maschinenlesbare
[Nachweis](migration-proofs/niedersachsen-native-retained-model-geojson-20261017.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Framegrößen beider
Richtungen je Fluss, Artefakthashes, vollständige Buildmetriken und Messgrenzen.
