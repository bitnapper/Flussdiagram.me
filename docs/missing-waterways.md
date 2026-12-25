# Nicht gerenderte Gewässer eingrenzen (#164)

Der vorhandene Regional-Build enthält bereits `build-report.json`, `catalogue.geojson` und `manifest.json`. Mit dem Diagnosebefehl lässt sich ein konkretes Gewässer ohne neuen Build prüfen:

```sh
flussdiagramme-diagnose --output-dir /pfad/zum/build --osm-relation-id 2404874
flussdiagramme-diagnose --output-dir /pfad/zum/build --osm-way-id 181726041
flussdiagramme-diagnose --output-dir /pfad/zum/build --wikidata-id Q21707224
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

Wasserweg-Relationen ohne Wikidata-ID erhalten im Regional-Build eine eigene interne Kennung `R<OSM-Relations-ID>` (beispielsweise `R15704005` für den Eckergraben). Sie bekommen ein eigenes Diagramm und sind über `#osm=relation/15704005` auswählbar; die Metadaten zeigen dabei keine erfundene Wikidata-ID. Bei gezielten Regional-Builds lässt sich `--wikidata-id R15704005` verwenden. Bereits erzeugte Builds müssen neu erstellt werden, damit der neue Katalogeintrag und das Diagramm vorhanden sind.

Eine OSM-only-Relation ohne nutzbare Hauptlaufkante wird nicht als auswählbares Diagramm veröffentlicht. Dazu zählen Relationen mit ausschließlich `side_stream`-, `outer`- oder Node-Mitgliedern sowie Flächen ohne Wasserlauf. Ein direktes Hauptlauf-Way ohne `waterway=*` kann den fließenden Typ der Relation übernehmen, solange es keine abweichende Linien- oder Flächenklassifikation wie `highway=*` oder `natural=*` trägt. Für QID-Relationen bleiben Fehlermeldungen und QA-Hinweise erhalten; ihre Einträge werden durch diese Einschränkung nicht ausgeblendet.

Benannte Wasserlauf-Ways ohne Wikidata-ID und ohne Mitgliedschaft in einer Wasserweg-Relation werden nach gleichem Namen und gemeinsamen Knoten in zusammenhängende Gewässer gruppiert. Eine getrennte Strecke gleichen Namens bleibt ein eigenes Gewässer. Die interne Kennung `W<kleinste Way-ID>` ist beispielsweise `W200`; jeder Way der Gruppe lässt sich über `#osm=way/<Way-ID>` finden. Für einen gezielten Renderlauf `--wikidata-id W200` verwenden. Unbenannte Ways werden nicht ohne belastbare Identität zu eigenständigen Gewässern erklärt; sie erscheinen weiterhin in den Netzdiagrammen benachbarter Flüsse.

Scheitert ein `R…`- oder `W…`-Diagramm mit `No main-river edges were found`, enthält sein Eintrag unter `build-report.json → rivers → diagnostics` die ausgewählten Hauptlauf-Ways samt `waterway=*`, Node-Anzahl, fehlenden Nodes und nutzbaren Kanten. Bei `R…`-Gewässern erscheinen außerdem die Rollen der Relationsmitglieder in der strukturellen QA. So lässt sich ein unvollständiger PBF-Ausschnitt von einer ungeeigneten Relation oder einer nicht unterstützten Way-Art unterscheiden. Nach einem Codeupdate genügt ein erneuter Lauf mit den bisherigen PBFs und `--resume`, um diese Diagnose zu aktualisieren; vollständige Diagramme werden wiederverwendet.

Beim Eckergraben kann die Ecker-Relation als Seitennetz zwischen genau dem Quell- und Mündungsknoten erscheinen; dieses Seitennetz umfasst zugleich einen Way des bereits identifizierten Mündungsgewässers Oker. Bei eindeutig gerichteten Verbindungen an beiden Enden und einem abweichend benannten, einzelnen Seitennetz wird die Ecker deshalb als waagerechter Quellfluss dargestellt und die Oker bleibt Mündungsgewässer. Bei zusätzlichen oder mehrdeutigen Anschlüssen bleibt die bisherige Seitennetz-Darstellung erhalten.

## Nicht geladene Relationsmitglieder (#164)

Im vollständigen Build-Report vom 28. September wurden alle 104 Gewässer mit `missing_main_relation_members` trotzdem gerendert. Diese Hinweise belegen unvollständige Geometrien, aber keinen Renderfehler. Ohne die ursprünglichen PBFs ist nicht erkennbar, ob die Mitglieder schon in der Quelle fehlten oder erst beim Laden verloren gingen.

Der folgende Abgleich liest **nur die im Report fehlenden OSM-IDs** aus denselben PBFs wie beim Build. Er rendert kein Gewässer neu. Die Dateinamen müssen mit `sources` im Report übereinstimmen; die PBFs sollten auch denselben Datenstand haben.

```sh
python3 scripts/audit-missing-members.py \
  --report dist-harz/build-report.json \
  --pbf-input /pfad/hamburg-latest.osm.pbf \
  --pbf-input /pfad/niedersachsen-latest.osm.pbf \
  --pbf-input /pfad/sachsen-anhalt-latest.osm.pbf \
  --pbf-input /pfad/thueringen-latest.osm.pbf \
  --output missing-members-audit.json
```

Die Zusammenfassung nennt die Anzahl unterschiedlicher fehlender Objekte. In `rivers` stehen pro Gewässer die Objekte unter `present_in_source` (möglicher Lade- oder Filterfehler, auch bei inzwischen aktualisierten PBFs) und `absent_from_sources` (außerhalb der Eingabe oder veralteter Relationsverweis). Für die weitere Untersuchung von #164 ist die erzeugte JSON-Datei ausreichend; die PBFs müssen nicht hochgeladen werden.

### Fehlerursachen im nativen Regional-Build

Im abgeschlossenen `build-report.json` enthält jeder fehlgeschlagene Fluss unter
`error.category` eine Kategorie. `failure_counts` zählt die Fälle je Kategorie.
Fehlende Zähler entsprechen null. Ältere Berichte können beide Felder weglassen.

| Kategorie | Bedeutung |
| --- | --- |
| `incomplete_extract` | Der Hauptlauf hat keine nutzbare Kante. Mindestens ein ausgewählter Way oder ein benötigter Knoten fehlt in den geladenen Daten. |
| `unsupported_waterway` | Alle ausgewählten Hauptlauf-Ways sind vorhanden, aber keiner hat einen unterstützten oder aus der Relation ableitbaren Gewässertyp. Das kann etwa bei einer Trinkwasserleitung vorkommen. |
| `processing_error` | Der Build scheiterte aus einem anderen Grund, etwa an degenerierter Geometrie, bei der Modellberechnung oder beim Schreiben der Ausgabe. |

Wenn Ways fehlen, hat der unvollständige Ausschnitt Vorrang vor der Typprüfung.
Ein fehlender Verweis im geladenen Datensatz belegt für sich allein keinen
Fehler in OSM. Sobald eine nutzbare Hauptlaufkante existiert, greift die normale
Modellberechnung. Status, Fehlerphase, Originalmeldung, Gesamtzahl unter
`summary.failed` und Exitcode bleiben unverändert.
