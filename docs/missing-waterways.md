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
| `render_failed` | `error_type` und `detail` aus dem Buildbericht prüfen. |
| `missing_manifest_entry` | Artefakte und Manifestgenerierung prüfen. |
| `rendered` | Web-Index, Browser und Darstellung der gesuchten Teilobjekte prüfen. |

Für die tatsächliche Behebung bitte die OSM-ID eines fehlenden Gewässers, den Stand des verwendeten PBF und die JSON-Antwort an Issue #164 hängen. Bei einem nur teilweise fehlenden Gewässer zusätzlich dessen Hauptgewässer nennen; dieser Befehl prüft den Buildstatus des ganzen Gewässers und ersetzt keine Segmentprüfung in `river.json` oder SVG.
