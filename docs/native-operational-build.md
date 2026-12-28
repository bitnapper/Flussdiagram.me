# Native Builds über Make, Buildscript und Upload

Der regionale CLI und die operativen Einstiegspunkte verwenden Rust. Vor dem
ersten Build den Release-Worker bauen oder installieren. Ohne eigene Pfadangaben
verwendet Make den Worker aus dem Cargo-Release-Verzeichnis und erzeugt bei
Bedarf `config/native-runtime.json`. Für eine abweichende Installation:

```sh
PBF_REGIONS='europe/germany/niedersachsen'
BUILD_OUTPUT='dist-niedersachsen'
BUILD_ENGINE=rust
BUILD_JOBS=auto
BUILD_NATIVE_CACHE_MIB=auto
BUILD_RUST_COMMAND=/absolute/prefix/bin/flussdiagramme-catalogue-geometry
BUILD_RUNTIME_CONFIG=/absolute/runtime.json
BUILD_CATCHMENTS=none
```

Installation und Hostprofil beschreibt der [regionale Rust-Modus](native-regional-cli.md).
`make build CONFIG=...` führt wie bisher Cleanup und Build aus;
`make incremental CONFIG=...` erhält bestätigte native Checkpoints.
`--build-engine`, `--rust-command`, `--runtime-config`, `--jobs`,
`--native-cache-mib` und `--output`
können die Konfigurationswerte ausdrücklich überschreiben. Ein fehlender
Worker, Fehler beim Erzeugen des Hostprofils und ungültige Jobgrenzen stoppen
den Start vor dem Cleanup. Das normale Cleanup bleibt auf echte `dist-*`-Ordner direkt
im Projekt beschränkt. Der externe Review-State wird dabei erhalten.

## RAM-Budget für größere Regionen

Rust verwendet ohne konfigurierte Vorgaben `BUILD_JOBS=auto` und
`BUILD_NATIVE_CACHE_MIB=auto`. Bestehende explizite Einstellungen, etwa
`BUILD_JOBS=14`, bleiben wirksam; für die automatische Parallelität diese Zeile
in der lokalen Konfiguration auf `auto` ändern.

Das automatische Datenbudget verwendet verfügbaren RAM mit 25 % Reserve
(mindestens 1024 MiB); Einzelheiten und Grenzen stehen im
[regionalen CLI-Vertrag](native-regional-cli.md). Es ersetzt die pauschale
2048-MiB-Grenze, die große Eingaben wie `europe/dach` früh abweisen konnte.
`BUILD_NATIVE_CACHE_MIB` akzeptiert auch eine positive MiB-Zahl; ein CLI-Override
hat Vorrang. Ungültige explizite Werte werden vor dem Cleanup abgewiesen.
Die RAM-Erkennung erfolgt beim Start des regionalen CLI. Dieses Schätzbudget ist
keine Garantie für den gesamten Prozessverbrauch. Eine DACH-Abnahme unter
30 GiB steht noch aus.

Beim isolierten Regionalimport ohne räumliche Begrenzung richtet Rust den
blockweisen Zugriff auf die Koordinatendatei vor der ersten Budgetprüfung
ein. Die Ausgabe `regional node table` nennt die Dateigröße. Für diese Tabelle
zählen im Schätzbudget der Blockindex und bis zu 128 Seiten mit je 256 Knoten.
Das gilt auch beim erneuten Öffnen mit diesem Zugriff im Index- und
Abschlussprozess. Ohne Seitenindex zählt eine Dateizuordnung weiterhin voll.
Der Platzbedarf für temporäre Dateien bleibt bestehen. Betriebssystem-Cache
und kurzzeitige Speicherbelegung können von der Schätzung abweichen.

Für räumliche Indizes im RAM rechnet Rust weiterhin mit 1 KiB pro
GEOS-Eintrag. Bei dateibasierten Indizes wird der GEOS-Baum nach dem Aufbau
freigegeben. Die anschließende Budgetprüfung berücksichtigt die Verzeichnisse
aller Indexebenen, den vollständig belegten Seitencache sowie die ID-Mengen
der Gewässerflächen. Während des Aufbaus kann der Speicherbedarf höher sein.

## Temporärer Speicherplatz des Regional-Builds

Der regionale CLI-Aufruf über Make oder die Admin-Konsole legt für den
Rust-Prozess ein privates Arbeitsverzeichnis neben dem Ausgabeordner an.
Ein gesetztes `TMPDIR` hat Vorrang. Beim Start zeigt die Konsole den Pfad und
den aktuell freien Platz an. Der Ordner wird nach Erfolg und bei regulären
Fehlern entfernt. Direkt gestartete Rust-Programme verwenden weiterhin das
temporäre Verzeichnis ihrer Umgebung.

Beim Import können die Knotentabelle, die aufgeteilten Quelldaten und die
Übergabedatei gleichzeitig Platz benötigen. Auch bei einem externen `TMPDIR`
bleiben die gefilterte PBF und das Flächenarchiv im Staging-Verzeichnis unter
dem Ausgabeordner und der regionale Snapshot neben dem Ausgabeordner.
Nach einem Abbruch kann der freie Platz deshalb wieder deutlich größer sein.
Für einen inkrementellen Lauf mit einem separaten, ausreichend großen Laufwerk
kann ein vorhandenes, beschreibbares Verzeichnis gewählt werden, zum Beispiel

```sh
df -h . /mnt/ssd/build-tmp
df -i . /mnt/ssd/build-tmp
TMPDIR=/mnt/ssd/build-tmp make incremental
```

## Catchments bleiben ein eigener Python-Schritt

`BUILD_CATCHMENTS=catchment-de` erhält den offiziellen Datenimport als separaten
Schritt nach erfolgreichem Rust-Build. Der native PBF-/Modellpfad erhält keine
Catchment-Optionen und führt keinen Python-Datentransfer aus. Der Helfer
`flussdiagramme-catchments --all --catchment-de` arbeitet auf `OUTPUT/site/`.
`BUILD_CATCHMENT_CACHE` und `BUILD_CATCHMENT_JOBS` konfigurieren ihn; Standard
sind `var/catchments/catchment-de.zip` und vier Helferthreads.
Der Import benötigt `ogr2ogr` aus GDAL. Bestehende Konfigurationen mit
`BUILD_CATCHMENTS=nlwkn` aktivieren ebenfalls Catchment-DE. Ein alter
Cachepfad mit `.geojson` verwendet eine separate Datei mit der Endung `.zip`.
Siehe [Einzugsgebiete](catchments.md).
`BUILD_CATCHMENTS=none` schaltet diesen Schritt aus, beispielsweise für einen
vollständig offline durchgeführten Kern-Build.

Schlägt der Rust-Aufruf fehl, startet der Import nicht. Ein Fehler des
separaten Imports ergibt einen Fehlerstatus. Die Kern-Website kann zu diesem
Zeitpunkt bereits erfolgreich erzeugt sein.
Der Benachrichtigungshelfer übernimmt native Cache-Treffer aus `cache.reused`,
wenn die ältere Zusammenfassung kein eigenes `reused_rivers` enthält.

## Öffentlichen Ordner hochladen

`make upload CONFIG=...` verwendet `BUILD_OUTPUT/site/`.
Ein explizites `scripts/upload.sh --source ORDNER` akzeptiert den Buildordner
(z. B. `dist-dach`) oder direkt den öffentlichen Ordner (`dist-dach/site`).
Enthält die Quelle ein `site/`-Verzeichnis oder den nativen Marker
`.native-build.json`, wird ausschließlich `site/` verwendet. Auch bei fehlender
oder unvollständiger Veröffentlichung gibt es keinen Rückfall auf private
Dateien im Buildordner. Flache Python-Ausgaben bleiben direkt verwendbar.

Vor dem tatsächlichen Upload kann die Quelle geprüft werden:

```sh
make upload ARGS="--source dist-dach --dry-run"
```

`scripts/build-regional-site.sh` und `scripts/analyze-build-size.py` akzeptieren
ebenfalls beide Verzeichnisebenen. Die Größenanalyse zählt nur die öffentliche
Website, nicht zusätzlich die internen nativen Flusskopien und Buildberichte.
Der Build selbst und seine Status-/Cache-Berichte verwenden weiterhin den
Buildordner; der native Einzugsgebietshelfer arbeitet bereits auf `OUTPUT/site/`.
Historische Migrations-Benchmarkskripte behalten ihre ausdrücklich festgelegten
Referenzlayouts. Der native Veröffentlichungszustand
`.native-publication-state.json` ist zusätzlich von rsync ausgeschlossen.
Die öffentliche `.well-known/security.txt` bleibt übertragbar.

Build und Upload bleiben getrennte Aktionen. Die Entwicklungstests ersetzen
rsync und Apprise durch lokale Testprogramme; sie veröffentlichen keine Daten
und senden keine Nachrichten.


## Validierung vom 21. Oktober 2026

88 gezielte Tests und die vollständige Python-Suite mit 12.859 Tests sind
bestanden. Rust-Worker und osmium waren für die Integrationstests ausdrücklich
konfiguriert. Die 22 neuen operativen Fälle prüfen Routing, Cleanup, CLI-Overrides,
Fehlerweitergabe, Benachrichtigungen und den öffentlichen Upload-Ordner mit lokalen
Testprogrammen. Auch Syntaxprüfungen und `make help` sind bestanden.

Der [Validierungsvermerk](migration-proofs/native-operational-validation-20261021.json)
bindet die Ergebnisse an den eingefrorenen Quellstand. Nach dem beobachteten
Testabschluss wurde die Laufzeitumgebung zurückgesetzt; die vollständigen lokalen
pytest-Logs sind verloren. Die beobachteten Ergebnisse werden deshalb als
Sitzungsnachweis und nicht als wiederhergestellte Rohlogs festgehalten.

Die [vollständige Niedersachsen-Abnahme](native-full-region.md) über den
installierten regionalen CLI ist mit drei erfolgreichen Läufen separat gesichert.
Der zusätzliche reale Durchlauf über `make build` und `make incremental` ist
inzwischen abgeschlossen (siehe unten). Der kontrollierte Python/Rust-Zeit-/Speichervergleich ist inzwischen für die
festgelegte 28-Ziele-Auswahl abgeschlossen (siehe unten). Die Entscheidung über
den globalen Standard wird mit der unten beschriebenen Umstellung umgesetzt.


## Reale Make-Abnahme nach Wiederherstellung

Der [Make-Nachweis](migration-proofs/native-make-20261021.json) verwendet den
zusammengeführten Stand von #518, ein neu gebautes/installiertes Release-Binary
und ein nicht-editierbar installiertes Python-Paket. Die 507 Quell-, Ressourcen-,
Test- und operativen Dateien sowie der ursprüngliche Niedersachsen-PBF wurden
gegen Git beziehungsweise den bekannten Eingabehash geprüft.

`make build` und `make incremental` verarbeiten dieselben 28 festgelegten Ziele:
27 erfolgreich, eine bekannte Zurückstellung, keine Renderfehler. Beide erzeugen
alle 494 öffentlichen Dateien bytegleich zur damaligen nativen Referenz. Dieser
Vergleich belegte noch keine vollständige Python-Parität. Der zweite Lauf verwendet alle
27 Gewässer wieder. Ein alter Cleanup-Marker wird entfernt, der externe
Review-State bleibt bytegleich, und die Benachrichtigungen melden korrekt
27 neue beziehungsweise 27 wiederverwendete Gewässer. Apprise wird ausschließlich
durch ein lokales Aufzeichnungsprogramm ersetzt; Catchments sind abgeschaltet.

`scripts/check-native-operational-performance.py --phase make --help` zeigt
den Aufruf für die Make-Prüfung gegen einen festgelegten Snapshot.
`--phase benchmark` misst den Rust-Build in Paaren aus Neuaufbau und
inkrementellem Lauf. Beide Modi prüfen die öffentlichen Datei-Hashes und den
Review-State. Für den Hash von `impressum.html` wird der bei jedem Lauf neu
gesetzte Build-Zeitstempel normalisiert. Referenz-Hashes aus aktuellen Builds
müssen dieselbe Normalisierung verwenden. Die verlinkten Abnahmen binden ihre
Referenzdateien an den jeweiligen historischen Buildstand.

## Auswahlabhängige Links: Korrektur vor der Zeitmessung

Der erste unabhängige Python-Pilot mit derselben 28-Ziele-Auswahl deckte zwei
Abweichungen auf: `rivers/Q137807905/river.json` und das zugehörige SVG.
Rust verlinkte den nicht ausgewählten `W643211565` (Innerste-Überleitung),
während Python das fallbackbasierte Linkziel leer lässt. Die übrigen 492
öffentlichen Dateien waren bytegleich. Der Pilot zählt nicht als akzeptierte
Performance-Messreihe.

Der native Build begrenzt seine Way-Linktabelle nun nach Auflösung der Auswahl
auf angeforderte, nicht durch aktive Review-Entscheidungen zurückgestellte Ziele.
Die Linktabelle ist bereits Teil der Cachebindung; eine Änderung erzwingt die
Neuberechnung angeforderter Checkpoints. Vier neue Regressionstests vergleichen
JSON und SVG mit der unabhängigen Python-Pipeline und prüfen Auswahländerungen.
Die [gesicherte Python-Referenz](migration-proofs/native-python-reference-20261021.json)
enthält die im Pilot beobachteten Hashes. Die erneute vollständige Prüfung aller
494 Dateien ist in allen zwölf kontrollierten Python-/Rust-Läufen bestanden.

## Abgeschlossener Python-/Rust-Vergleich und Make-Nachtest

Der [vollständige Messnachweis](migration-proofs/native-performance-20261021.json)
bindet zwölf akzeptierte Läufe an Implementierung
`d054594c88ac7bf6930db2a69ca282493640fe70`, 509 Quell-/Test-/Ressourcendateien,
installierten Python-Code, Release-Binary, Laufzeitprofil und Referenzdateien.
Je Backend werden drei Paare aus Neuaufbau und inkrementellem Lauf gerechnet;
die Backend-Reihenfolge wechselt zwischen den Wiederholungen. Gemeinsame Parameter:
vollständiger Niedersachsen-PBF vom 15. Oktober (508.022.013 Bytes), zwei Arbeiter,
Metro-Layout, 28 festgelegte Ziele und dieselbe Veröffentlichungsbox.

Jeder Lauf liefert 27 erfolgreiche Gewässer, eine bekannte Zurückstellung,
keinen Fehler und alle 494 öffentlichen Dateien bytegleich zur unabhängig
bestätigten Python-Referenz. Inkrementell werden jeweils alle 27 Gewässer
wiederverwendet. Der externe Review-State bleibt unverändert. Die Berichte
bestätigen reine Python-Komponenten im Referenzpfad und freigegebene Retained-
Zähler im Rust-Pfad.

| Modus | Python-Median | Rust-Median | Verhältnis Python/Rust | Summierter Spitzen-RSS Python / Rust |
| --- | ---: | ---: | ---: | ---: |
| Neuaufbau | 70,165 s | 26,122 s | 2,69× | 7,99 / 3,24 GiB |
| Inkrementell | 68,057 s | 13,257 s | 5,13× | 4,20 / 2,81 GiB |

Die Laufzeiten reichen frisch von 65,321–77,449 s (Python) und
25,599–27,838 s (Rust), inkrementell von 64,659–73,101 s beziehungsweise
13,216–13,609 s. Die Medianzeit sinkt in dieser Auswahl um 62,77 % beziehungsweise
80,52 %. Der Median des abgetasteten summierten Spitzen-RSS sinkt um 59,45 %
beziehungsweise 33,10 %. Dieser RSS-Wert kann gemeinsam genutzte Seiten mehrfach
zählen und ist keine Messung des tatsächlichen gesamten physischen RAM-Verbrauchs.
50-ms-Abtastung kann kurze Spitzen übersehen.

Während der Messung liefen keine lokalen Compiler oder Tests parallel. Gemessen
wurde auf einem geteilten Linux-Host, mit 8 GiB cgroup-Speicherlimit und acht
CPU-Zeitkontingenten. Der Ausgabecache war frisch beziehungsweise ausdrücklich
inkrementell; der Betriebssystem-Cache wurde nicht geleert. Drei Wiederholungen
belegen den Effekt für diese feste Auswahl, keine allgemeine Beschleunigung
aller 12.085 Gewässer oder anderer Betriebsumgebungen. Die ältere vollständige
Niedersachsen-Abnahme wird durch diesen Nachweis nicht rückwirkend einem neuen
Binary zugeschrieben.

Der [Make-Nachtest nach der Linkkorrektur](migration-proofs/native-make-post-link-fix-20261021.json)
besteht ebenfalls: `make build` in 25,853 s und `make incremental` in 13,589 s,
jeweils 494 bytegleiche Dateien. Cleanup, unveränderter Review-State, 27 Cache-
Treffer im Folgelauf und korrekte lokal aufgezeichnete Benachrichtigungen sind
geprüft. Diese beiden Funktionsläufe fließen nicht in die obigen Mediane ein.
Es gab keinen Upload und keine echte Benachrichtigung.

Die Linkkorrektur besteht 327 gezielte Integrationstests, 92 Rust-Tests,
Rustfmt, Clippy und den Release-Build; [Logs und Quellbindung](migration-proofs/native-link-scope-validation-20261021.json).
Die vollständige Python-Suite wurde für diese kleine Korrektur nicht erneut
ausgeführt. PR #519 wurde während der Messreihe zusammengeführt; dieser Nachtrag
ergänzt die abschließenden Nachweise. Die beiden neueren Impressumsänderungen
auf `main` bleiben erhalten; die Messartefakte gehören ausdrücklich zum oben
gebundenen Quellstand.

Für die Reproduktion des historischen Python-/Rust-Vergleichs gilt der im
Messnachweis gebundene Quellstand.

## Umstellung bestehender Installationen

In bestehenden Konfigurationen mit `BUILD_ENGINE=python` den Wert auf
`rust` ändern oder die Zeile entfernen. Für abweichende Rust-Pfade
`BUILD_RUST_COMMAND` und `BUILD_RUNTIME_CONFIG` konfigurieren. Die Prüfung des
Workers und die Erzeugung eines fehlenden Hostprofils erfolgen vor dem Cleanup.

Für die Umstellung eines alten Python-Builds ist ein frischer Rust-Build in
einem neuen Ausgabeordner möglich. `make incremental` setzt native Checkpoints
voraus. Für den Upload bereits vorhandener öffentlicher Dateien aus einem alten
Build kann der Ordner explizit mit `--source` angegeben werden.
