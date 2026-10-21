# Native Builds über Make, Buildscript und Upload

Der zusammenhängende Rust-Modus ist auch über die bestehenden operativen
Einstiege konfigurierbar. Bestehende Konfigurationen ohne `BUILD_ENGINE`
verwenden weiterhin Python. Für eine native Konfiguration:

```sh
PBF_REGIONS='europe/germany/niedersachsen'
BUILD_OUTPUT='dist-niedersachsen'
BUILD_ENGINE=rust
BUILD_JOBS=auto
BUILD_RUST_COMMAND=/absolute/prefix/bin/riverfahrplan-catalogue-geometry
BUILD_RUNTIME_CONFIG=/absolute/runtime.json
BUILD_CATCHMENTS=none
```

Installation und Hostprofil beschreibt der [regionale Rust-Modus](native-regional-cli.md).
`make build CONFIG=...` führt wie bisher Cleanup und Build aus;
`make incremental CONFIG=...` erhält bestätigte native Checkpoints.
`--build-engine`, `--rust-command`, `--runtime-config`, `--jobs` und `--output`
können die Konfigurationswerte ausdrücklich überschreiben. Fehlende native
Programme/Hostkonfigurationen und ungültige native Jobgrenzen werden vor dem
Cleanup abgewiesen. Das normale Cleanup bleibt auf echte `dist-*`-Ordner direkt
im Projekt beschränkt. Der externe Review-State wird dabei erhalten.

## Catchments bleiben ein eigener Python-Schritt

`BUILD_CATCHMENTS=nlwkn` erhält den offiziellen Datenimport als separaten
Schritt nach erfolgreichem Rust-Build. Der native PBF-/Modellpfad erhält keine
Catchment-Optionen und führt keinen Python-Datentransfer aus. Der Helfer
`riverfahrplan-catchments --all --nlwkn` arbeitet auf `OUTPUT/site/`.
`BUILD_CATCHMENT_CACHE` und `BUILD_CATCHMENT_JOBS` konfigurieren ihn; Standard
sind `var/catchments/nlwkn-all.geojson` und vier Helferprozesse.
`BUILD_CATCHMENTS=none` schaltet diesen Schritt aus, beispielsweise für einen
vollständig offline durchgeführten Kern-Build.

Schlägt der Rust-Aufruf fehl, startet der Import nicht. Ein Fehler des
separaten Imports ergibt im neuen Rust-Betriebsablauf einen Fehlerstatus,
obwohl die native Kern-Website bereits erfolgreich erzeugt sein kann.
Die bestehende Python-Buildroute behält ihren integrierten Import.
Der Benachrichtigungshelfer übernimmt native Cache-Treffer aus `cache.reused`,
wenn die ältere Zusammenfassung kein eigenes `reused_rivers` enthält.

## Öffentlichen Ordner hochladen

Bei `BUILD_ENGINE=rust` verwendet `make upload CONFIG=...` ausschließlich
`BUILD_OUTPUT/site/`; Python verwendet weiterhin `BUILD_OUTPUT/`.
Ein explizites `upload.sh --source ORDNER` bezeichnet immer genau den
öffentlichen Ordner. Es wird kein Verzeichnis erraten und kein privater
Buildordner als Ersatz verwendet. Der native Veröffentlichungszustand
`.native-publication-state.json` ist zusätzlich von rsync ausgeschlossen.
Die öffentliche `.well-known/security.txt` bleibt übertragbar.

Build und Upload bleiben getrennte Aktionen. Die Entwicklungstests ersetzen
rsync und Apprise durch lokale Testprogramme; sie veröffentlichen keine Daten
und senden keine Nachrichten. Die operative Standardumschaltung bleibt bis
zur vollständigen regionalen Abnahme und dem kontrollierten Performance-/
Speichervergleich ausdrücklich konfiguriert, statt bestehende Installationen
automatisch umzuschalten.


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
inzwischen abgeschlossen (siehe unten). Offen bleiben der kontrollierte
Python/Rust-Zeit-/Speichervergleich und die anschließende Entscheidung über den
globalen Standard.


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

Reproduktion: `scripts/check-native-operational-performance.py --phase make --help`.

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
494 Dateien im kontrollierten Python-Lauf ist Voraussetzung für eine Messabnahme.
