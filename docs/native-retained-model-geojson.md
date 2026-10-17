# GeoJSON aus dem gehaltenen Batch-Modell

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
Geometrieberechnung oder Dateischreiben geprüft. Native Publikation nutzt ihn
automatisch, wenn ein gehaltenes Modell vorhanden ist. Python-GeoJSON, freie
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
