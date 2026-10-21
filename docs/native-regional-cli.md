# Rust-Modus im regionalen Standardaufruf

`riverfahrplan-regional-build --build-engine rust` verbindet den bestehenden
CLI-Einstieg mit dem zusammenhängenden Rust-Build. Python übersetzt Optionen
und liest den Abschlussbericht; PBF-Import, Auswahl, Index, Fingerprints,
Review-State, Modelle und vollständige Website-Veröffentlichung laufen in Rust.
Die Python-Datensatz- und Modellpfade werden in diesem Modus nicht aufgerufen.

```sh
riverfahrplan-regional-build --build-engine rust \
  --rust-command /absolute/prefix/bin/riverfahrplan-catalogue-geometry \
  --runtime-config /absolute/runtime.json \
  --pbf-input /absolute/region.osm.pbf --osmium-command /absolute/osmium \
  --output /absolute/dist-region --region-bbox 9.8,51.5,11.2,52.2 \
  --layout-preset metro --jobs auto
```

Installation und Hostkonfiguration: [nativer Einstieg](native-runtime-profile.md).
Der öffentliche Ordner ist **`dist-region/site/`**. Der übergeordnete Ordner
enthält native Checkpoints und den Build-Report und wird nicht als Website
ausgeliefert. Der Python-Modus bleibt bis zur vollständigen regionalen
Betriebsabnahme Standard; `build.sh`, Make-Ziele und Upload-Konfiguration
werden durch diesen Schritt nicht automatisch umgeschaltet.

Mehrere PBFs und `--wikidata-id` mit Q-, R- oder W-Kennungen sind wie bisher möglich.
Explizite IDs überstimmen die automatische Zielauswahl; eine zusätzlich
angegebene Box begrenzt dann ausschließlich den Fließgewässerkatalog.
Ohne IDs wird die [native regionale Auswahl](native-regional-selection.md)
verwendet. Gebietsdaten, verbundene Stillgewässer und vollständige Website
sind im regionalen Rust-Modus eingeschaltet. `--web-assets` wählt einen eigenen
Ressourcenbestand; Standard sind die installierten Paketressourcen.
`--site-url`, Layout, Vertikalskalierung und `--incremental` werden übernommen.
`--native-model-batch-size 0` verwendet hier den nativen Standard von vier
Modellen; 1–1024 wählt ein explizites Batch-Limit. Das CLI-Speicherbudget
`--native-cache-mib` bleibt standardmäßig 2048 MiB.

Ein leerer, nach Cleanup verbliebener Ausgabeordner wird vor einem frischen
Aufruf entfernt. Befüllte Ordner werden dabei nicht gelöscht oder übernommen;
native Wiederverwendung erfordert `--incremental` und einen nativen Besitzstand.
Python-Rendercaches sind keine nativen Checkpoints.

Zusatzoptionen für `--resume`, Standalone-Zweitausgaben, benutzerdefinierte
Stylesheets, einzelne Backend-Mischer, Worker-Reuse und Catchment-Import werden
vor dem Build abgewiesen. Sie werden nicht still ignoriert. Netzwerk-/Catchment-
Werkzeuge bleiben separate Python-Werkzeuge. `--fail-on-render-error` behält die
bisherige CLI-Semantik: abgeschlossene Builds mit einzelnen Renderfehlern
ergeben nur mit dieser Option einen Fehlerstatus; fatale native Fehler sind
immer Fehler. Der direkte Rust-Aufruf verwendet weiterhin seinen Exit-2-Vertrag.

## Review-State

Standard ist dieselbe externe Datei wie bisher:
`dist-region-review-state.json` neben dem Ausgabeordner. `--review-state` kann
einen anderen expliziten Pfad wählen. Die Datei muss außerhalb des nativen
Ausgabeordners liegen; Symlinks werden abgewiesen. Native Schreiber sperren eine
benachbarte `.lock`-Datei. Python- und Rust-Builds dürfen denselben Prüfstand
nicht gleichzeitig schreiben; die bisherige Python-Klasse verwendet diese
native Sperre nicht.

Die bestehenden Entscheidungen aus `build_deferrals.DEFERRALS` werden durch
den Entwicklungs-Exporter in das native Profil aufgenommen. Im regionalen
Rust-Modus sind sie aktiv. Der direkte native Einstieg aktiviert sie explizit
mit `--review-state DATEI`. Ohne diese Option bleibt sein bisheriger Vertrag
erhalten. Schema-127-Pläne können ein optionales `review`-Objekt mit
`state_path` und einer `decisions`-Map aus Kategorie und Begründung tragen.

Der Datenfingerprint ist identisch zu `DatasetFingerprints.signature` auf dem
indizierten Teildatensatz mit leeren Links und `{"review_schema":1}`.
Bestehende Schema-1-Baselines werden unverändert gelesen. Eine erste Baseline
wird atomar gespeichert, bevor der Build fortfährt. Eine Datenänderung ergibt
`review_required` und überschreibt die bestätigte Baseline nicht. Unveränderte
Daten ergeben `deferred`. Beide Fälle überspringen die Modellberechnung und
werden nicht als Renderfehler gezählt. Der externe Prüfstand überlebt Cleanup.
Bericht, Status, Begründungen und Review-Felder bleiben zu Python kompatibel;
die native Zeile ergänzt `river_id`. Der native Abschlussbericht enthält die
bisherigen `*_rivers`-Zusammenfassungsfelder für Benachrichtigungen.

## Automatische Parallelität

Native `--jobs auto` reserviert rechnerisch einen CPU-Kern und 1024 MiB
verfügbaren RAM, schätzt 512 MiB je Modellthread und begrenzt auf vier Threads
sowie die Zahl ausgewählter Aufgaben. Mindestens ein Thread bleibt erlaubt.
Rusts `available_parallelism` berücksichtigt die für den Prozess verfügbare
Parallelität; dieser Wert kann vom alten `os.cpu_count()` abweichen.
Unter Linux werden `MemAvailable` und cgroup-v1/v2-Grenzen berücksichtigt.
Ohne ermittelbaren RAM gelten CPU-, Aufgaben- und Vier-Thread-Grenze.
Dies ist eine Schätzung und keine RSS-Begrenzung oder Messung des Gesamtspeichers.

`--jobs 1..32` wählt explizite Threads, begrenzt durch die Zahl der Aufgaben.
Der Report enthält `workers` und `job_limits` mit den Auswahlgründen.
Im direkten nativen Aufruf ist `--jobs` alternativ zu `--workers` möglich.
Ohne `--jobs` bleibt dessen bisheriger Standard unverändert.
`--publication-bbox` ergänzt dort den Katalogfilter für explizite IDs.

Der native Bericht enthält native Stufenzeiten; die bisherigen Python-
`build-metrics.json`-Dateien werden in diesem Modus nicht erzeugt. Vollständige
regionale Betriebsabnahme, Umschaltung der operativen Standardkonfiguration und
kontrollierter Gesamtzeit-/Speichervergleich bleiben anschließende Arbeit.
