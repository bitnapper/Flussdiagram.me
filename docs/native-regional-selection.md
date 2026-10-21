# Native regionale Gewässerauswahl

`--native-build --all-rivers` ermittelt Q-/R-/W-Gewässer aus den bereits
importierten PBF-Daten. Eine vorgeschaltete Python-Katalogerzeugung entfällt.
Die Auswahl verwendet dieselben nativen Gruppen wie der Katalog und sortiert
die Identitäten lexikografisch wie der bisherige regionale Build.

```sh
/absolute/prefix/bin/riverfahrplan-catalogue-geometry --native-build \
  --runtime-config /absolute/runtime.json --pbf-input /absolute/region.osm.pbf \
  --osmium-command /absolute/osmium --output /absolute/new-build \
  --all-rivers --region-bbox 9.8,51.5,11.2,52.2 \
  --exclude-river-id Q258109 --exclude-river-id Q91891598 \
  --areas --waterbodies --website --web-assets /absolute/web
```

Hostkonfiguration und Installation stehen im [nativen Laufzeitprofil](native-runtime-profile.md).
Ohne Bounding Box werden alle Katalogidentitäten des Extrakts ausgewählt,
einschließlich unvollständiger Geometrien. Mit Bounding Box zählt eine echte
Linienüberschneidung mit dem geschlossenen Rechteck; Randberührung zählt,
bloße Überlappung der Hüllrechtecke reicht nicht. Fehlende Nodes bleiben
Segmentlücken. Ausgewählte Gewässer werden vollständig verarbeitet und nicht
auf die Box zugeschnitten. Die Auswahl hält bei der Geometrieprüfung jeweils
nur die Segmente einer Gruppe zusätzlich, keinen vollständigen GeoJSON-Katalog.

`--region-bbox` und das wiederholbare `--exclude-river-id` erfordern
`--all-rivers`. Explizite `--river-id`-Werte und automatische Auswahl sind
gegenseitig ausgeschlossen. Die Box braucht vier endliche Zahlen mit West < Ost
und Süd < Nord. Doppelte oder ungültige Ausschlüsse werden abgewiesen.
Ein Ausschluss außerhalb der verfügbaren Auswahl ist zulässig und bleibt im
Bericht als angeforderter Ausschluss nachvollziehbar. Höchstens 100.000
ausgewählte Identitäten werden verarbeitet.

Die Ausschlüsse sind explizite Aufrufoptionen. Der native Einstieg liest keine
Python-Deferrals oder bestehenden regionalen Review-State-Dateien ein. Im
Beispiel stehen die beiden bisher zurückgestellten Fälle; ihr bestehender
Fingerprint-/Wiedervorlage-Vertrag muss bei der späteren regionalen CLI-
Integration übernommen werden. Dieser Schritt führt keine neue automatische
Zurückstellungsentscheidung ein.

## Plan, Ausgabe und Cache

Im Schema-127-Plan ist `river_ids` für automatische Auswahl leer; das neue
optionale Feld lautet beispielsweise:

```json
{
  "selection": {
    "region_bbox": [9.8, 51.5, 11.2, 52.2],
    "exclude_river_ids": ["Q258109", "Q91891598"]
  }
}
```

`--plan` validiert und schreibt nur diesen noch nicht aufgelösten Plan.
Die Identitäten werden bei der Ausführung nach genau einem PBF-Import
bestimmt. Der Build-Report ergänzt `selection` mit Box, verfügbarer Anzahl,
angeforderten und tatsächlich getroffenen Ausschlüssen sowie den ausgewählten
IDs. Eine leere Auswahl ist ein erfolgreicher Auftrag ohne Gewässerbatches.
Fehler einzelner ausgewählter Gewässer bleiben isoliert und ergeben Exit 2.

Die Box begrenzt auch den veröffentlichten Fließgewässerkatalog, ohne dessen
Linien zu beschneiden. Ausschlüsse verhindern das Rendern; im räumlich
passenden Katalog bleiben diese Gewässer mit `diagram_available: false`
sichtbar. Verbundene Stillgewässer werden wie bisher anschließend ergänzt.
Bereits gerenderte private Checkpoints bleiben bei einer kleineren Auswahl
erhalten. Der öffentliche Site-Snapshot enthält ausschließlich aktuell
erfolgreiche Diagramme. Eine spätere Erweiterung der Auswahl kann unveränderte
Checkpoints wiederverwenden. Die Box bindet den Site-Cache, ohne die
gewässerspezifischen Kern-Ergebnisse unnötig zu invalidieren.

Die bisherige regionale Standard-CLI, automatische Workerwahl und der
Review-State-Vertrag bleiben für den nächsten Integrationsschritt erhalten.
Eine vollständige regionale Betriebsabnahme und der kontrollierte Vergleich von
Gesamtzeit und Speicher sind weiterhin ausstehend.
