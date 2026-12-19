# Gebietsmetadaten im direkten Rust-Build

Der Schema-127-Auftrag `--build-rivers` ordnet mit `areas: true` Verwaltungs- und
Schutzgebiete ohne Python-Aufrufe zwischen PBF-Import und Veröffentlichung zu.
Der Plan-Helfer setzt das optionale Feld mit `--areas`. Standard ist `false`;
ältere Pläne ohne das Feld behalten die bisherige Ausgabe.

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input region.osm.pbf --river-id QTEST \
  --output /absolute/output --plan /absolute/plan.json --areas
flussdiagramme-catalogue-geometry --build-rivers < /absolute/plan.json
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

Der optionale [Wasserflächen-Snapshot](native-river-waterbodies.md) ist integriert.
Globales Manifest/Katalog, Website-Finalisierung und das installierbare native
Standardprofil bleiben nächste Integrationsgrenzen. Bestehende regionale
CLI- und Backend-Standards werden mit diesem Schritt nicht umgestellt.

## Abnahme

Geprüft sind 12.459 Python-Tests, 91 Rust-Tests, Rustfmt, Clippy mit
`-D warnings`, Release-Build und Installationstest des Wheels. 667 gezielte
Python-Tests sind Teil der Gesamtsuite; darunter sind 44 neue Integrationsfälle.
Sie vergleichen Q-/R-/W-Gewässer mit unabhängiger Python-Geometrie, Innenringe,
Grenzverläufe, Berührungen, unvollständige Relationen und PBF-Überlappungen.
Sie prüfen auch Optionswechsel, geänderte Grenzen, Dateigrenzen, knappes Budget,
Python-Kommandowächter und Wiederaufnahme nach SIGKILL.

Die reale Abnahme verwendet denselben fixierten Niedersachsen-PBF und dieselben
32 Gewässer wie die vorherige direkte Build-Abnahme:

| Lauf | Ergebnis |
| --- | --- |
| Ohne Gebiete | 96 Dateien bytegleich zur bisherigen Abnahme |
| Mit Gebieten | 32 River-JSON-Dateien bytegleich zur unabhängigen Python-Referenz |
| Vollständiger Trefferlauf | 32 Treffer, kein Modellbatch und kein Grenzimport |
| Beschädigte angereicherte River-JSON | 31 Treffer, genau ein Gewässer neu berechnet |

Die Python-Referenz verwendet einen eigenen Gebietsindex mit 2.141 Gebieten und
32.876 separat aus dem PBF gelesenen Hauptlaufknoten. 162 Hauptlauf- und 780
Abzweig-Gebietszuordnungen stimmen einschließlich Reihenfolge und Match-Typen
überein. Alle 64 SVG-/GeoJSON-Dateien und 390 QA-Befunde (383 Modell-, 7 Structural
QA) bleiben unverändert. Die Reparatur stellt alle 96 angereicherten Dateien
bytegenau wieder her; unbetroffene Checkpoints bleiben unverändert. Alle
abschließenden Retained-Zähler sind null.

476 Quell-/Testdateien wurden vor und nach jedem realen Lauf gegen den
Implementierungsstand geprüft. Der native Prozess lief mit fehlschlagenden
Python-Kommandowächtern. Diese funktionale Abnahme ist kein kontrollierter
Gesamtregions-Performance- oder RSS-Vergleich.

[Testnachweise](migration-proofs/native-river-areas-validation-20261020.json),
[Originalpläne, Berichte und Dateihashes](migration-proofs/native-river-areas-20261020.json)
und das [ausgeführte Skript](migration-proofs/native-river-areas-20261020.py) sind
archiviert. Die Originalpläne/-berichte sind verlustfrei komprimiert und durch
SHA-256 gebunden. Doppelte Indexeinträge in den Zusammenfassungen sind durch
Anzahl/Schätzung ersetzt; die Originalberichte bleiben vollständig erhalten.
Das Skript dokumentiert die damaligen absoluten Laufzeitpfade. PBF, Werkzeuge und
lokale Hilfsdateien werden aus den gebundenen Eingaben und dem Git-Stand ergänzt.
