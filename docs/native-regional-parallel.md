# Parallele Flussjobs mit nativer Region

Der native Regionalmodus unterstützt explizite Jobzahlen und `auto`:

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
riverfahrplan-regional-build \
  --pbf-input var/pbf/niedersachsen-latest.osm.pbf --output dist-native \
  --model-backend native --regional-backend native \
  --structural-qa-backend rust --jobs 2 --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --layout-preset metro --fail-on-render-error
```

Die Quelldaten werden einmal in den regionalen Rust-Worker importiert.
Katalog, QA, Auswahl und Fingerprints laufen im Koordinator wie zuvor.
Nur kompakte Flussausschnitte und Renderoptionen werden an die Prozesse
übergeben. Standardmäßig öffnet und schließt jeder neue Flussjob einen eigenen
Rust-Worker. Optional verwendet `--native-worker-reuse` einen Worker pro
Poolprozess über mehrere Jobs wieder; siehe [Lebensdauer und Fehlergrenzen](native-worker-reuse.md).
Jeder Job liest seine frische Teilmenge direkt aus einer vom Regionalworker
geschriebenen temporären Datei und führt Modellkomposition und Ausgabe aus. Python serialisiert keinen zweiten OSM-Import für diesen Worker.
Details: [direkte Übergabe](native-subset-transfer.md).
Es gibt keinen PBF-Import pro Renderprozess und keine
vollständige Python-Region im nativen PBF-Vorbereitungspfad.

Die Prozesse starten mit `spawn`. Sie erben keine laufenden Sessions,
Worker-Pipes oder Hintergrundthreads und übernehmen keine vollständige
Python-Region per `fork`. API-Aufrufer aus eigenen Skripten müssen ihren
Buildaufruf deshalb unter `if __name__ == '__main__':` stellen. Die CLI und
das Benchmarkskript erfüllen dies bereits.

Es sind höchstens so viele Flussjobs ausstehend wie effektive Prozesse;
es wird nicht der gesamte Katalog mit vorbereiteten Datensätzen eingereiht.
Ergebnisse und Publikationsreihenfolge bleiben nach Kennung sortiert,
unabhängig von der Fertigstellungsreihenfolge. Fehler eines Gewässers werden
wie bisher berichtet; weitere Gewässer können fertiggestellt werden.
Jeder Job schließt seinen Worker auch bei Fehlern. Nach allen Jobs wird die
regionale Quelle vor der globalen Publikation freigegeben. Übergebene
Sessions und fremde Handles bleiben Eigentum des Aufrufers.

`--jobs 1` behält den bisherigen schnellen Pfad ohne erneuten Import der
Flussdaten. Parallelität verursacht zusätzliche Prozessstarts und
Serialisierung; kleine Auswahlen müssen dadurch nicht schneller werden.
PBF-Vorbereitung, Auswahl und globale Publikation bleiben seriell.

## Speicher, Cache und Messung

- `--native-cache-mib` ist ein geschätztes Budget je Rust-Worker. Eine
  übergebene regionale Session behält ihr bestehendes Budget; neue Flussworker
  verwenden den Optionswert. Budgets reservieren nicht vorab diesen Speicher.
  Sie begrenzen weder die Summe noch temporäre Allokationen oder Python-RSS.
- `auto` verwendet die bestehende CPU-/RAM-Heuristik: höchstens vier Prozesse,
  1 GiB Reserve, geschätzt 512 MiB je Flussprozess. Verfügbarer Speicher wird
  nach regionalem Import und Indexaufbau bestimmt. Große Flüsse können mehr
  benötigen; explizite Jobzahlen werden nicht automatisch auf RAM begrenzt.
- `--incremental` verwendet dieselben inhaltsbasierten Signaturen bei jeder
  Jobzahl. Wiederverwendete Gewässer starten keinen Renderjob oder Rust-Worker.
  `--resume` bleibt für native Backends gesperrt.
- `build-metrics.json` enthält effektive/angeforderte Jobzahl und Jobgrenzen.
  Der direkte Transfer erfasst Exportzeit und Dateigröße unter
  `rivers[].preparation_phase_seconds` sowie `native_subset_import_seconds`
  unter `rivers[].phase_seconds`. Die ursprüngliche Variante aus #446 erfasste
  stattdessen `native_import_seconds` unter `model_stages_seconds`.
- `worker_process_peak_rss_mib` erfasst weiterhin nur den Python-Prozess,
  nicht seinen Rust-Unterprozess. Auch der RSS-Wert des Benchmarkskripts ist
  kein Gesamt-RAM-Wert; dafür muss der gesamte Prozessbaum gemessen werden.

Für die ursprüngliche Parallelisierung aus #446 blieben Rust-Worker und
Protokoll unverändert; die anschließende direkte Übergabe erweitert beide.
Eine gemeinsame, gleichzeitig von mehreren Modelljobs verwendete native
Region und parallele globale Publikation sind noch nicht implementiert.

## Prüfung

Die Integrationstests führen echte Prozesse mit Release-Worker aus und
vergleichen serielle/parallele Diagramme, GeoJSON, Manifest, Katalog und
Gebietszuordnung, einschließlich zusätzlicher eigenständiger SVGs.
Sie decken direkte PBF-Vorbereitung und übergebene Datensätze, `jobs=2` und
`auto`, Wiederverwendung über verschiedene Jobzahlen, einen fehlenden Fluss,
Publikationsfehler sowie die unveränderte Nutzbarkeit fremder Sessionwerte ab.

280 gezielte Python-Tests bestehen, zusätzlich zwei Lebensdauertests für
den Workerbesitz bei normaler Rückkehr und unerwarteter Ausnahme. Die gesamte
Python-Suite wurde nicht erneut ausgeführt. Rust-Quellen und Release-Worker
sind gegenüber #445 unverändert; die Integrationstests nutzen diesen Worker.

## Niedersachsen: zwei Läufe je Jobzahl, Stand #446

Gleiche 508-MB-PBF vom 15.10.2026, Metro, Elbe, Oker und Mühlengraben,
keine Wiederverwendung. Die vier frischen Builds liefen nacheinander in der
Reihenfolge `1, 2, 2, 1`, ohne andere Builds oder Tests gleichzeitig.

| Jobs | CLI-Zeit, Lauf 1 / 2 | Flussphase, Lauf 1 / 2 | Prozessbaum-Peak-RSS, Lauf 1 / 2 |
| --- | ---: | ---: | ---: |
| 1 | 80,60 / 81,23 s | 31,26 / 32,26 s | 4,248 / 4,246 GiB |
| 2 | 71,65 / 70,01 s | 23,49 / 22,77 s | 4,291 / 4,291 GiB |

Im Mittel sinkt die gesamte CLI-Zeit hier um 12,5 %, die Flussphase um
27,2 %. Die übrigen seriellen Phasen begrenzen den Gesamtgewinn. Während der
parallelen Flussphase werden Regionalworker und zwei Flussworker gleichzeitig
beobachtet; es bleiben keine Renderfehler oder Wiederverwendungen übrig.
Kein Lauf löst den vorgeschalteten Speicherschutz aus.

Alle 475 veröffentlichten Dateien sind zwischen allen vier Builds bytegleich.
Auch alle fachlichen Berichtsfelder stimmen überein; nur die langsamste
Phase samt Laufzeit ist vom Berichtvergleich ausgenommen. Ausgenommen vom
Dateivergleich sind Zeit-/Buildberichte und Backend-/Fingerprint-Cachezustände.
Zur zuvor gesicherten Python-Referenz stimmen 474 Dateien überein. Die einzige
Abweichung ist die inzwischen in `main` geänderte Impressumsseite; alle vier
Builds entsprechen dort den aus dem aktuellen Quelltext erzeugten,
versionierten Webassets. Fachliche Berichtsfelder stimmen auch mit der
Python-Referenz überein, abgesehen von der ausdrücklichen Backendwahl.

Das sind drei ausgewählte Diagramme und keine Abnahme aller 12.089
Kataloggewässer oder ein allgemeiner Skalierungsnachweis. Die RSS-Summe wird
alle 50 ms über den Prozessbaum einschließlich Rust und osmium abgetastet;
gemeinsame Seiten können mehrfach zählen, kurze Spitzen fehlen.

Eingabe-/Quell-/Workerhashes, Artefakthashes, Zeiten, Überlappungszählung und
vollständiger Sampler stehen im
[Nachweis](migration-proofs/niedersachsen-native-parallel-20261017.json).
Der Sampler beendete alle vier Builds erfolgreich; seine nachgelagerte
Impressumsprüfung musste anschließend die normale Asset-Versionierung
berücksichtigen. Diese Korrektur und der separate Abschlussvergleich sind
im Nachweis offengelegt; Messwerte wurden dabei nicht verändert.
