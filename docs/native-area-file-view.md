# Gebietszuordnung mit kompakter Dateiansicht

Die native Regionalpipeline liest bei der Gebietszuordnung kein vollständiges
River-Modell mehr in ein Python-Dictionary ein. Schema 99
(`--river-area-view`) liefert aus der vorhandenen `river.json` nur Hauptpfad,
Koordinaten der direkten Verzweigungen, Flusskennung und SHA-256 der Eingabe.
Knotenkennungen werden als Dezimaltext übertragen und in Python verlustfrei
in Ganzzahlen umgewandelt. Die bestehenden Gebietsabfragen und ihre GEOS-/Compare-
Prüfungen verwenden diese kleine Ansicht.

Schema 100 (`--river-area-update`) erhält die berechneten Gebietslisten und
den Eingabe-Hash. Rust liest die Datei begrenzt, prüft Identität und Hash und
verwendet denselben geordneten Gebiets-Schreiber wie Schema 98. Eine zwischen
Ansicht und Update veränderte Datei wird nicht überschrieben. Die neuen
Aufrufe benötigen keine Modell- oder Regionshandles und verlängern deren
Lebensdauer nicht. Schema 98 bleibt für bestehende Aufrufer verfügbar.

Die Update-Bestätigung enthält exakte Schema-/Identitäts-/Pfadfelder,
positive Bytezahl und Ausgabe-SHA-256. Python prüft Form und Grenzen und liest
die Stagingdatei in Blöcken von höchstens 64 KiB. Länge und Hash müssen stimmen,
bevor die Datei atomar veröffentlicht wird. Die vollständige JSON-Struktur
und Identität prüft der native Schreiber vor dem Schreiben. Die Python-
Ausgabekontrolle konstruiert kein vollständiges Modell mehr. Fehler erhalten
das Original, entfernen Staging und lassen erfolgreich antwortende Sessions
benutzbar. Hashprüfung ersetzt dabei keine unabhängige semantische Referenz:
Compare liest absichtlich das volle Python-Modell und vergleicht sowohl Ansicht
als auch sämtliche Ausgabebytes.

Der Python-Modellbackend bleibt auf seinem bisherigen Pfad. Im nativen Backend
sind weiterhin Python-Orchestrierung, Gebietsgeometrien, Gebietsabfragen und
kleine Ergebnislisten beteiligt. Andere globale Publikationsadapter lesen
weiterhin Modelle; vollständig native Veröffentlichung ist damit nicht fertig.
Die zusätzliche Ansicht verursacht einen weiteren IPC-Aufruf pro Datei und
überträgt Pfad-/Koordinateninformationen. Die Ausgabe wird weiterhin vollständig
vom Datenträger gelesen, jedoch blockweise ohne Python-JSON-Dekodierung.
Worker-Session und eigenständiger Prozess werden unterstützt. Worker mit
Schema 99/100 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
