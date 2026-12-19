# Gehaltene Region im seriellen Regional-Build

Historischer Nachweis des ersten seriellen Einstiegs. Der aktuelle Modus
unterstützt auch [parallele Flussjobs](native-regional-parallel.md) und
[Vorbereitung ohne vollständige Python-Region](native-regional-preparation.md).

Der Regional-Build kann die Region samt Auswahlindizes in einem nativen Worker
halten. Der neue Modus ist ausdrücklich wählbar; Python bleibt Standard:

```sh
PYTHONPATH=src python -c 'from flussdiagramme.regional import main; raise SystemExit(main())' \
  --pbf-input niedersachsen.osm.pbf --output dist-native \
  --model-backend native --regional-backend native --jobs 1 \
  --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Der CLI-Ablauf lädt seine bisherigen Python-Daten für Katalog, QA und Export.
Zusätzlich importiert der native Worker dieselben PBFs einmal und erstellt
seine Auswahlindizes einmal. Für jeden Fluss liefert Rust geordnete IDs;
Python bildet daraus eine Ansicht auf seine vorhandenen OSM-Objekte für
Fingerprints und Adapter. Bei einem Cache-Treffer wird kein nativer
Flussdatensatz und kein Modell aufgebaut. Bei einem Cache-Fehlschlag entsteht
die gehaltene Teilmenge direkt aus der nativen Region. Die Modellstufen nutzen
dieses Handle ohne erneuten Import eines Python-OSM-Payloads.

Die native Teilmenge wird nach jedem Fluss freigegeben, auch bei Renderfehlern.
Der native Modelleinstieg entfernt nur seinen eigenen Modellzustand und lässt
das geliehene Dataset-Handle bestehen. Nach dem letzten Flussjob
wird die regionale Quelle samt Index vor der globalen Geometriepublikation
freigegeben. Bei früheren Buildfehlern übernimmt die äußere Bereinigung dies. Eine übergebene Session und
andere darin gehaltene Werte bleiben Eigentum des Aufrufers.

## Verträge und Grenzen

- `--regional-backend native` benötigt `--model-backend native --jobs 1`.
  Automatische oder parallele Jobs werden vor dem Workerstart abgelehnt.
- `--native-cache-mib` setzt das geschätzte Worker-Budget, Standard 2048 MiB.
  Es ist keine physische RAM-Grenze; Python-Region, temporäre Berechnungen,
  native Laufzeiten und Hilfsprozesse benötigen zusätzlichen Speicher.
- Python-Katalog, strukturelle QA, Cache-Fingerprints, regionale Gebietszuordnung,
  Manifest und Web-Publikation bleiben im bestehenden Regionalablauf erhalten.
  Die bestehenden Einstellungen ihrer Backends gelten weiter.
- Die Cache-Signatur enthält die regionale Backendwahl zusätzlich zum
  Worker-/Laufzeitvertrag. `--incremental` kann unveränderte Flüsse wiederverwenden;
  ein Wechsel der regionalen Backendwahl invalidiert den Render-Cache.
  `--resume` bleibt für native Backends gesperrt.
- Dies ist ein serieller Einstieg. Die Python-Region entfällt noch nicht;
  eine Verringerung des gesamten RAM-Bedarfs wird nicht vorausgesetzt.

`build_regional_site(..., regional_backend="native", model_backend="native",
jobs=1, rust_command=..., native_cache_mib=...)` importiert alternativ den
bereits vorhandenen Python-Datensatz einmal in den Worker. Für große Regionen
kann `native_region_pbf_paths=[...]` zusammen mit `osmium_command=...` den
direkten Import wählen. Diese PBFs müssen exakt dem übergebenen, mit den
regionalen Filtern geladenen Python-Datensatz entsprechen. Der CLI stellt
diesen Zusammenhang aus denselben Eingaben her; der API-Einstieg prüft vorab
zusätzlich die Objektanzahlen, keinen vollständigen Inhaltsdigest. Große
JSON-Importe unterliegen weiterhin der Anfragegrößengrenze der Session.
Eine übergebene `RustWorkerSession` behält ihr bereits gewähltes Budget.

Zeitberichte enthalten den einmaligen `native_regional_import_seconds`-Wert,
die native Indexvorbereitung sowie je neu gebautem Fluss `native_subset_seconds`.
Die Gesamtzeit des Builds enthält die regionale Vorbereitung. Für wiederholte
Messungen unterstützt `scripts/benchmark-build.py` dieselben beiden neuen
Optionen; dessen bestehender RSS-Wert erfasst weiterhin nur den Hauptprozess.

## Lokale Prüfung

273 gezielte Tests mit Release-Worker bestehen. Dazu gehören 16 neue Tests
für den Regionalablauf und vier zusätzliche Benchmarkfälle. Vollständige
Fixture-Builds vergleichen Diagramme, Manifest und Katalog einschließlich
Gebietszuordnung. Sie sichern einmaligen Dataset-/PBF-Import, ausgelassene
Python-Auswahl/Hydrologie, Cache-Wiederverwendung, Backendwechsel,
Limitfehler und Freigabe bei Katalog-, Render- und Abschlussfehlern ab.
Ein zusätzlicher Lebensdauertest prüft ausdrücklich, dass bei Beginn der
globalen Nachbereitung keine regionale Quelle oder Auswahlindizes mehr
gehalten werden. Die gesamte Python-Suite wurde nicht erneut ausgeführt.
Rust-Quellen und Release-Worker sind gegenüber dem Vorgänger unverändert.

## Echter Niedersachsen-Build

Auf dem korrigierten Quellstand wurden Python und nativer Regionalmodus
nacheinander mit derselben Geofabrik-PBF vom 15.10.2026 ausgeführt: Metro,
`jobs=1`, Elbe, Oker und Mühlengraben, keine Wiederverwendung. Beide Builds
verarbeiten drei Diagramme fehlerfrei und veröffentlichen einen Katalog mit
12.089 Gewässern. Das ist keine Abnahme aller 12.089 Diagramme.

Alle 475 veröffentlichten Dateien sind bytegleich, einschließlich der zwölf
bisherigen Referenzdateien (neun Diagrammdateien, Manifest, Gesamtkatalog und
Web-Index), Katalogkacheln, Objektindex, Wasserflächen und Webdateien.
Ausgenommen sind die erwartungsgemäß unterschiedlichen Build-/Zeitberichte
und die Backend-/Fingerprint-Zustände des Render-Caches. Regionale
Gebietszuordnung und komplette CLI-Nachbereitung sind Teil dieses Nachweises.

| Frischer Einzellauf | CLI-Zeit | Abgetastete Prozessbaum-RSS |
| --- | ---: | ---: |
| Python | 94,85 s | 4,20 GiB |
| Native Region und Modelle | 136,14 s | 6,56 GiB |

Der neue Modus ist in diesem Lauf langsamer und benötigt mehr Speicher. Die
zusätzliche gehaltene Region ersetzt die Python-Datenhaltung noch nicht.
Ein Lauf pro Modus ohne wechselnde Wiederholungen belegt keinen allgemeinen
Leistungsgewinn. Während der beiden akzeptierten Läufe liefen keine anderen
Builds oder Tests. RSS wird alle 50 ms über CLI und Hilfsprozesse summiert;
geteilte Seiten können mehrfach zählen und kurze Spitzen fehlen.

Ein vorheriger unvollständiger Lauf wurde vom Speicherschutz während der
globalen Publikation abgebrochen. Daraus entstand die frühzeitige Freigabe
der Quelle/Indizes nach den Flussjobs. Der korrigierte Lauf endet regulär
ohne Schutzabbruch; der erste Versuch gehört nicht zur Abnahme oder zum
Leistungsvergleich.

Eingabe-, Quell-, Worker- und Artefakthashes sowie Zeit-/RSS-Werte stehen im
[Nachweis](migration-proofs/niedersachsen-regional-driver-20261016.json).
Offen bleiben parallele Koordination, Abbau der vollständigen Python-Region
und eine wiederholte breitere Leistungs-/RAM-Abnahme. GitHub-CI ist auf
Nutzerwunsch keine Abschlussbedingung; Python bleibt Standard.

Der anschließende kompakte CLI-Pfad gibt die temporäre Python-Region bereits
nach Katalog und QA frei und lädt gezielte Adapterrecords nach. Ablauf,
Besitzvertrag und neuer Nachweis: [native-compact-region.md](native-compact-region.md).
