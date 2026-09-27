# Nicht gerenderte Gewässer eingrenzen (#164)

Der vorhandene Regional-Build enthält bereits `build-report.json`, `catalogue.geojson` und `manifest.json`. Mit dem Diagnosebefehl lässt sich ein konkretes Gewässer ohne neuen Build prüfen:

```sh
riverfahrplan-diagnose --output-dir /pfad/zum/build --osm-relation-id 2404874
riverfahrplan-diagnose --output-dir /pfad/zum/build --osm-way-id 181726041
riverfahrplan-diagnose --output-dir /pfad/zum/build --wikidata-id Q21707224
```

Die JSON-Antwort enthält `status` und eine kurze Erklärung:

| Status | Nächste Prüfung |
| --- | --- |
| `not_in_catalogue` | Eingangsdaten und PBF-Abdeckung, Wikidata-Tag sowie Regionsfilter prüfen. Für OSM-IDs lässt sich ohne Quelldaten nicht unterscheiden, welcher dieser Schritte die Ursache ist. |
| `not_selected` | Auswahlparameter des Builds prüfen. |
| `rendered_as_branch` | Das Objekt ist in der GeoJSON eines anderen Gewässers vorhanden; dessen SVG und Web-Darstellung prüfen. Verbindungsgewässer aus #169 können diesen Status haben. |
| `render_failed` | `error_type` und `detail` aus dem Buildbericht prüfen. |
| `missing_manifest_entry` | Artefakte und Manifestgenerierung prüfen. |
| `rendered` | Web-Index, Browser und Darstellung der gesuchten Teilobjekte prüfen. |

Die Referenzfälle #169 (Stimmecke, Eckergraben und Ableitung zur Odertalsperre) sowie #170 (Hornungstalbach, Way 335590941) wurden bereits in eigenen Änderungen behandelt. Für einen weiterhin fehlenden Fall bitte die OSM-ID, den Stand des verwendeten PBF und die JSON-Antwort an Issue #164 hängen. Bei einem nur teilweise fehlenden Gewässer zusätzlich dessen Hauptgewässer nennen; dieser Befehl prüft den Buildstatus und ersetzt keine Segmentprüfung in `river.json` oder SVG.
