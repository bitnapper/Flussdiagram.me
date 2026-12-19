# Strukturprüfung der gehaltenen nativen Region

Der serielle native Regionalmodus verwendet bei `--structural-qa-backend rust`
die bereits importierte Region. Die neue lesende Worker-Operation
`dataset_structural_qa` erhält nur den Dataset-Handle und die ausgewählten
Gewässerkennungen. Die vollständigen Python-Listen für Nodes, Ways und
Relationen werden für diese Prüfung nicht mehr aufgebaut und übertragen.

```sh
flussdiagramme-regional-build --pbf-input region.osm.pbf --output dist-native \
  --regional-backend native --model-backend native --jobs 1 \
  --structural-qa-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

`compare` führt dieselbe gehaltene native Prüfung aus und vergleicht deren
Befunde mit Python. Unterschiede bleiben Fehler. `python` bleibt der Standard;
der regionale Python-Modus und die eigenständige native Strukturprüfung
verwenden weiterhin ihre bisherigen Einstiege.

Die nativen Regeln werden gemeinsam genutzt. Im gehaltenen Einstieg werden
Way-Knotenfolgen sowie Way- und Relations-Tags ausgeliehen. Temporäre ID-Listen,
Nachschlagetabellen, Relationsmitglieder und Befunde werden weiterhin angelegt.
Die Anfrage verändert weder Datensatz noch Auswahlindex oder Modellzustand.
Fehlende Handles und Handles des falschen Datentyps liefern Anwendungsfehler;
danach bleibt die Sitzung verwendbar. Ungültige Operationsschemata werden wie
bei den bisherigen Worker-Operationen als Protokollfehler abgelehnt; der
Python-Wrapper schließt diese Sitzung. Ein ersetzter Handle liefert Befunde
des neuen Datensatzes.

Die Python-Antwortprüfung ist für beide nativen Einstiege identisch. Der
gehaltene Datensatz enthält normalisierte OSM-Records; die gesonderten
Standalone-Verträge für nicht normalisierte Relationsmitglieder bleiben dort
geprüft.

Dies ist der QA-Baustein für einen Regionalstart ohne vollständige
Python-OSM-Region. Der neue explizite PBF-Pfad verwendet ihn inzwischen auch
für die [native Regionalvorbereitung](native-regional-preparation.md).
Die folgenden Prüfwerte betreffen den ursprünglichen QA-Teilschritt; aus
ihnen wird kein Zeit- oder RAM-Vorteil für vollständige Regionalbuilds abgeleitet.

## Lokale Prüfung

297 gezielte Python-Tests bestehen: 296 im gemeinsamen Lauf der gehaltenen
und eigenständigen Strukturprüfung, nativen Regionalintegration, kompakten
Python-Region und regionalen QA; ein anschließend ergänzter Test prüft die
Handle-Freigabe bei einem erzwungenen Vergleichsfehler. 129 dieser Tests
gehören zur neuen gehaltenen Strukturprüfung. Abgedeckt sind Befunddetails
und Reihenfolgen, Auswahlfilter, Unicode und normalisierte Referenzen,
Handle-Ersetzung, lesende Fehler, unveränderte Speicherzähler, vollständige
Fixture-Publikationen und der kompakte Einstieg aus einer PBF-Fixture.

40 Rust-Tests, rustfmt und Clippy für alle Targets mit `-D warnings` bestehen.
Die gesamte Python-Suite und ein erneuter großer Niedersachsen-Build wurden
für diesen abgegrenzten Teilschritt nicht ausgeführt. GitHub-CI ist wie vom
Projektinhaber gewünscht keine Abschlussbedingung.
