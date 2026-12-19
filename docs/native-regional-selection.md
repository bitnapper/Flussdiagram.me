# Native regionale Gewässerauswahl

`--native-build --all-rivers` ermittelt Q-/R-/W-Gewässer aus den bereits
importierten PBF-Daten. Eine vorgeschaltete Python-Katalogerzeugung entfällt.
Die Auswahl verwendet dieselben nativen Gruppen wie der Katalog und sortiert
die Identitäten lexikografisch wie der bisherige regionale Build.

```sh
/absolute/prefix/bin/flussdiagramme-catalogue-geometry --native-build \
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

Die Ausschlüsse sind explizite Aufrufoptionen und unabhängig vom Review-State.
Der [regionale Rust-Modus](native-regional-cli.md) übernimmt inzwischen den
bestehenden Fingerprint-/Wiedervorlage-Vertrag. Der direkte native Einstieg
aktiviert diese Prüfung optional mit `--review-state`; ohne diese Option
liest er keine Review-State-Datei ein. Im Beispiel stehen die beiden bisher
zurückgestellten Fälle als explizite Ausschlüsse.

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
Checkpoints wiederverwenden, sofern auch die daraus abgeleitete Linktabelle
unverändert ist. Eine Änderung der ausgewählten Linkziele invalidiert die
angeforderten Kern-Checkpoints konservativ. Die Box bindet den Site-Cache;
bei identischer Gewässerauswahl bleibt der Kern-Cache verwendbar.

Die regionale Standard-CLI bietet inzwischen einen expliziten Rust-Modus
mit automatischer Threadwahl und kompatiblem Review-State.
Eine vollständige regionale Betriebsabnahme und der kontrollierte Vergleich von
Gesamtzeit und Speicher sind weiterhin ausstehend.

## Abnahme vom 21. Oktober 2026

Der Implementierungsstand `88da631cce98003ab22076145f30955703233173` besteht
12.802 Python-Tests und 91 Rust-Tests sowie rustfmt, Clippy, Release-Build und
Wheel-Smoke-Test. 296 gezielte Tests enthalten 25 neue Auswahlfälle. Sie prüfen
unter anderem echte Linienkontakte, bloß überlappende Hüllrechtecke,
Randberührungen, leere Auswahlen, Ausschlüsse und spätere Wiederaufnahme,
geänderte Boxen bei identischer Gewässerauswahl sowie Plan-/CLI-Fehler.
Der [Validierungsnachweis](migration-proofs/native-regional-selection-validation-20261021.json)
enthält Logs, Versionen und die 492 verifizierten Quell-/Test-Blobs.

Die [reale Abnahme](migration-proofs/native-regional-selection-20261021.json)
verwendet denselben fixierten Niedersachsen-PBF (508.022.013 Bytes) wie die
vorherige Laufzeitprofil-Abnahme. Der Python-Gebietsfilter auf deren gebundenem
Gesamtkatalog liefert für `[10.36, 51.90, 10.48, 51.96]` exakt dieselben
27 Gewässer wie die native Auswahl: acht Q-, 17 R- und zwei W-Identitäten.
Es wurde kein neuer vollständiger Python-PBF-Build gerechnet.

Alle 27 Diagramme werden erfolgreich erzeugt. Ein separater nativer Aufruf
mit den expliziten Referenz-IDs erzeugt dieselben 204 Dateien unter `rivers/`
und `waterbodies/`, einschließlich JSON, GeoJSON, SVG und SEO-HTML.
QA-Ergebnisse stimmen überein. Der regionale Fließgewässerkatalog entspricht
dem unabhängigen Python-Filter; 24 verbundene Stillgewässer werden ergänzt.
Die regionale Site enthält 51 Katalogobjekte, drei Kacheln, 51 SEO-Objektseiten,
256 Objektindex-Shards und insgesamt 494 öffentliche Dateien.

| Lauf | Native Prozesszeit | Öffentliche Dateien |
| --- | ---: | ---: |
| Automatische Auswahl und Neuaufbau | 26,842 s | 494 |
| Explizite Referenz-IDs, vollständiger Quellkatalog | 28,429 s | 652 |
| Automatische Auswahl mit Cache-Treffern | 12,107 s | 494 bytegleich zum Neuaufbau |
| Reparatur des beschädigten Website-Index | 14,307 s | 494 bytegleich zum Neuaufbau |

Der explizite Referenzlauf veröffentlicht weiterhin den gesamten Quellkatalog
mit 161 Kacheln; die verschiedenen Dateizahlen sind daher beabsichtigt.
Beide inkrementellen Läufe verwenden alle 27 Gewässer erneut und berechnen
keinen Modellbatch. Die ausgeführten Programme stammen aus einem separaten
Installationsverzeichnis; Python-Aufrufe sind für native Planerzeugung und
Build gesperrt. Alle Retained-Zähler werden freigegeben. Vor und nach jedem
Lauf sind PBF, Programme und alle 492 Quell-/Test-Blobs geprüft.
Diese einzelnen Funktionsläufe belegen keinen allgemeinen Zeit- oder
Speichervorteil. Geprüft wurde Linux, keine FreeBSD-Betriebsumgebung.

Reproduktion: `PYTHONPATH=src python scripts/check-native-regional-selection.py --help`.
Der Prüfer benötigt zusätzlich den gebundenen vollständigen Referenzkatalog aus
der Laufzeitprofil-Abnahme; dessen SHA-256 wird vor Verwendung abgeglichen.
