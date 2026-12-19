# Funktionsprofil der warmen Cacheprüfung

`scripts/profile-native-cache.py` zeichnet einen bestehenden Build mit Linux
`perf` auf. Es kompiliert keinen Worker und ändert keine Cache-Signaturen.
Der Schalter `FLUSSDIAGRAMME_NATIVE_PROFILE_CACHE=1` überspringt ausschließlich
die Wiederverwendung des gesamten Builds; einzelne Flüsse bleiben cachefähig.

## Ein Aufruf für den DACH-Lauf

Linux `perf` muss installiert und Sampling für den aufrufenden Benutzer erlaubt
sein. Verwende exakt dieselbe Binärdatei, dieselben Eingaben und dieselbe
Konfiguration wie beim bereits warmen Lauf. Nur die Skripte aktualisieren;
für dieses Profil ist kein Rust-Neubuild erforderlich.

Wenn der vorhandene warme Cache mit der lokalen Release-Binärdatei aus dem
bisherigen Vergleich aufgebaut wurde:

```sh
python3 scripts/profile-native-cache.py -- make incremental \
  'ARGS=--rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry --stats'
```

Weitere Make-Argumente wie `CONFIG=build-dach.conf` gehören hinter `--` zum
Build-Befehl. Ohne eigenen Befehl startet das Skript `make incremental
ARGS=--stats`; dabei gilt der konfigurierte `BUILD_RUST_COMMAND`. Das kann
eine andere Binärdatei sein als die lokale Release-Datei. Den zur vorhandenen
Cache-Ausgabe passenden Pfad deshalb ausdrücklich beibehalten.

Das Skript meldet sein neues Ausgabeverzeichnis unter
`var/profiles/native-cache-*`. Optional legt `--output PATH` einen bestimmten
neuen Ordner an; vorhandene Ordner werden abgewiesen.

Zuerst läuft eine kurze `perf`-Vorprüfung mit denselben Sampling-Optionen.
Scheitert sie, wird der Build nicht gestartet. Es erfolgen keine automatischen
Berechtigungs-, Kernel- oder Installationseingriffe. Bei erfolgreicher
Vorprüfung folgt genau ein Build mit fortlaufender Konsolenausgabe. Anhand des
bisherigen DACH-Laufs sind ungefähr elf Minuten zuzüglich Profiling-Aufwand
einzuplanen. Die Laufzeit unter Sampling ist kein neuer Beschleunigungsnachweis.

## Ergebnis

| Datei | Inhalt |
| --- | --- |
| `build.log` | vollständige Build- und perf-Ausgabe |
| `functions.txt` | CPU-Samples je Funktion ohne aufaddierte Aufrufanteile |
| `callers.txt` | Aufrufketten und aufaddierte Anteile |
| `selection.txt` | Aufrufbericht mit Symbolfilter `regional_subset` |
| `binaries.txt` | von perf erkannte Binärdateien und Build-IDs |
| `profile.json` | tatsächlicher Befehl, Optionen, Toolversion und Exitcodes |
| `perf.data` | Rohprofil für weitere lokale Auswertungen |
| `preflight.log`, `preflight.data` | Ergebnis der kurzen Vorprüfung |

Für die erste Auswertung genügen `functions.txt`, `callers.txt`,
`selection.txt`, `binaries.txt`, `build.log` und `profile.json`.
Die große Rohdatei zunächst lokal behalten. Gescheiterte Berichte und
Build-Fehler bleiben als Fehler sichtbar; vorhandene Messdateien werden
nicht gelöscht.

## Grenzen der Messung

Das Sampling verwendet `cpu-clock:u` mit 49 Hz und DWARF-Aufrufketten mit
8192 Byte Stack-Dump. Kindprozesse erben die Aufzeichnung, sodass auch die
getrennten Rust-Modell- und Finalisierungsprozesse erfasst werden.
Die Optionen entsprechen den Beschreibungen in
[perf record](https://man7.org/linux/man-pages/man1/perf-record.1.html) und
[perf report](https://man7.org/linux/man-pages/man1/perf-report.1.html).

CPU-Samples zeigen ausgeführten Benutzercode, keine blockierte I/O-Zeit oder
Kernelarbeit. Prozentwerte sind keine Wandzeit in Sekunden. Die aufaddierten
Aufrufanteile überlappen und dürfen nicht zusammengerechnet werden.
Fehlende/entfernte Symbole, Inlining und abgeschnittene Aufrufketten können
die Zuordnung einschränken; ein leerer Auswahlbericht bedeutet nicht, dass
die Auswahl keine Zeit brauchte. Dafür bleiben der allgemeine Aufrufbericht
und das Rohprofil erhalten. Die Binärdateien bis zur Auswertung beibehalten.

Die Messung soll zeigen, ob beispielsweise Mengenoperationen, Speicher-
allokationen oder GEOS-Abfragen innerhalb der Gewässerauswahl dominieren.
Erst diese Zuordnung begründet die nächste Optimierung.
