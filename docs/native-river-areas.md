# Gebietsmetadaten im direkten Rust-Build

Der Schema-127-Auftrag `--build-rivers` ordnet mit `areas: true` Verwaltungs- und
Schutzgebiete ohne Python-Aufrufe zwischen PBF-Import und Veröffentlichung zu.
Der Plan-Helfer setzt das optionale Feld mit `--areas`. Standard ist `false`;
ältere Pläne ohne das Feld behalten die bisherige Ausgabe.

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input region.osm.pbf --river-id QTEST \
  --output /absolute/output --plan /absolute/plan.json --areas
riverfahrplan-catalogue-geometry --build-rivers < /absolute/plan.json
```

Die Plan-Vorbereitung bleibt ein Verwaltungshelfer; der Rust-Auftrag startet sie
nicht. Für die Wiederaufnahme wird ein neuer Plan mit denselben Eingaben und
`--incremental --areas` erstellt.

## Geometrie und Lebensdauer

Ein separater Import liest aus denselben geordneten PBFs
`wr/boundary=administrative,national_park,protected_area`. Die Grenzgeometrien
werden nicht in die Gewässerteildatensätze kopiert. Der vorhandene native
Gebietsindex wird einmal pro Auftrag angelegt, sobald ein Gewässer neu berechnet
werden muss. Bei ausschließlich gültigen Cachetreffern entfällt dieser Import
samt Index. Gewässerimport, Inhaltsprüfungen und Structural QA laufen weiterhin.

Die Regeln entsprechen dem regionalen Build: Verwaltungsgebiete ohne
`admin_level` oder mit Level 2/4 bleiben ausgeschlossen. Hauptläufe erhalten nur
Gebiete mit positiver Schnittlänge im Inneren; Berührungen und Grenzverläufe
zählen nicht. Abzweigpunkte erhalten bedeckende Gebiete mit `match: interior`
oder `boundary`. Innenringe werden ausgespart. Unvollständige, offene,
verschachtelte oder ungültige Grenzrelationen werden nach dem bestehenden
Gebietsvertrag übersprungen. PBF-Extrakte können lückenhafte Metadaten ergeben.

Die Hauptlaufkoordinaten stammen aus der gehaltenen nativen Gewässerquelle;
es gibt keine Modell- oder Koordinatenrundreise durch Python. Der Index bleibt
über alle Modellbatches erhalten und wird vor dem Abschlussbericht freigegeben.
Seine Schätzung zählt gemeinsam mit Quelle, Regionalindex und Modellen gegen
`retained_limit_bytes`. Diese Grenze ist keine RSS-Grenze; vorübergehender
Importspeicher wird dadurch nicht zum speicherbegrenzten Stream.

## Veröffentlichung und Cache

Die Anreicherung ergänzt `river.json` um `metadata.traversed_areas` und
`branches[].junction_areas`. SVG, GeoJSON, Modellfakten und Modell-QA bleiben
unverändert. Die Datei wird im privaten Staging angereichert; erst danach werden
Dateigrößen/SHA-256 berechnet und Dateien samt Cachezustand veröffentlicht.
Ein Checkpoint enthält dadurch bereits vollständige Gebietsmetadaten. Bei einem
fehlgeschlagenen Ersatz bleiben die bisherigen Dateien und ihr Zustand erhalten.

Der Cache bindet `areas` zusätzlich zu den vollständigen PBF-Inhalten, Regeln
und nativen Werkzeugen. Das Umschalten in beide Richtungen und jede inhaltliche
PBF-Grenzänderung erzwingen Neuberechnung. Ein Treffer prüft die endgültige
angereicherte Datei; eine erneute Gebietsabfrage ist nicht nötig. Die konservative
PBF-Bindung gilt auch für Änderungen außerhalb der ausgewählten Gewässer.

Der Abschlussbericht ergänzt `areas.enabled`, `areas.index_prepared` und die
gegebenenfalls vorhandene Indexbestätigung unter `areas.index`.
`timings.area_index_seconds` misst Grenzimport und Indexaufbau zusammen. Je neu
veröffentlichtem Gewässer misst `phase_seconds.area_enrichment` die Anreicherung;
sie ist bereits in der Veröffentlichungszeit enthalten. Bei Treffern bleibt
`phase_seconds` leer. Die zusätzlichen Retained-Zähler `area_indices` und
`area_bytes` sind bei vollständigem Abschluss null.

Stehende Gewässer, Manifest/Katalog, Website-Finalisierung und das installierbare
native Standardprofil bleiben nächste Integrationsgrenzen. Bestehende regionale
CLI- und Backend-Standards werden mit diesem Schritt nicht umgestellt.

## Abnahme

Die Abnahmebelege werden nach den Prüfungen ergänzt.
