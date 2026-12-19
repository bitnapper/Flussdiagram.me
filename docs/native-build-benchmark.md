# Reproduzierbare Build-Messungen nach Backend

`scripts/benchmark-build.py` kann jetzt den gesamten Regional-Build explizit
mit `--model-backend python|rust|compare|native` messen. Python bleibt Standard.
Native Varianten benötigen `--rust-command`; diese Prüfung erfolgt vor dem
Anlegen eines Messverzeichnisses. Für jeden Backend-Vergleich ein eigenes neues
Verzeichnis verwenden, zum Beispiel:

```sh
PYTHONPATH=src python scripts/benchmark-build.py \
  --pbf-input niedersachsen.osm.pbf --wikidata-id Q701512 \
  --jobs 1 --runs 3 --model-backend native \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --work-dir build/benchmarks/oker-native
```

Für den Python-Vergleich `--model-backend python` und ein anderes Verzeichnis
setzen. Die gleichen PBFs, IDs, Jobs und Layoutparameter verwenden. `compare`
führt zusätzlich Python-Referenzprüfungen aus und ist kein reiner Rust-Zeitwert.

Der Bericht enthält Backend-Auswahl, Worker-/PROJ-/GEOS-Fingerabdrücke sowie den
Hash des Benchmark-Skripts. Änderungen an diesen Dateien oder Eingaben während
der Messung machen den Bericht ungültig. Isolierte Ausgaben, unveränderte
Eingabehashes, gleiche Ausgabemanifeste und fehlende Cache-Wiederverwendung
bleiben Voraussetzungen. Ein Fehler lässt den unvollständigen Bericht stehen.

`parent_peak_rss_mib` misst weiterhin nur den Regional-Hauptprozess. Der Bericht
kennzeichnet diesen Umfang ausdrücklich: Render-Worker, native Worker und
osmium fehlen. Diese Zahl ist keine Gesamt-RAM-Abnahme. Für eine vollständige
Abnahme fehlen weiterhin reale PBFs, Prozessbaum-Spitzenmessung und eine
visuelle Prüfung größerer Gewässer.

Prüfstand: 86 gezielte Benchmark-/Einstiegsfälle bestehen mit Release-Worker.
Zusätzlich wurden Python und native je zweimal mit einer synthetischen
Quellzusammenfluss-PBF durch den vollständigen Build geschickt. Manifest,
River-JSON, SVG und GeoJSON sind bytegleich. Das prüft den Messablauf und ist
kein Nachweis realer Laufzeit-/Speichervorteile. Der begrenzte Nachweis steht in
`migration-proofs/native-build-benchmark-20261016.json`.

Für den seriellen Build mit gehaltener Region zusätzlich
`--regional-backend native --jobs 1 --native-cache-mib 6144` verwenden. Der
Bericht speichert regionale Backendwahl und Worker-Budget; diese Optionen
werden an jeden isolierten CLI-Lauf weitergegeben. Dies verändert den
beschriebenen Umfang der Hauptprozess-RSS-Messung nicht. Ablauf und Grenzen:
[native-regional-driver.md](native-regional-driver.md).
