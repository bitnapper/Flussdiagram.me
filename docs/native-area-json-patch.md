# Gebietsmetadaten ohne vollständige Modell-Rückübertragung

Nach den Modell- und SVG-Exporten ergänzt die Regionalpipeline
`metadata.traversed_areas` und die `junction_areas` der direkten Verzweigungen.
Die gehaltenen nativen Batch-Modelle und die Region sind dann bereits
freigegeben. Der bisherige freie Schema-84-Schreiber sendete für jede Datei das
vollständige von Python gelesene und ergänzte Modell erneut zum Rust-Worker.

Schema 98 (`--river-area-json`) liest stattdessen die bestehende `river.json`
im Dateisystem. Python sendet Flusskennung, Eingabe-/Stagingpfad, Eingabegrenze
und nur die berechneten Gebietslisten als geordneten JSON-Text. Die bestehende
Gebietsberechnung und ihr GEOS-/Compare-Verhalten bleiben erhalten. Modelle
oder Graphen werden dafür nicht länger gehalten; der Adapter benötigt keine
Handles und unterstützt Worker-Session und eigenständigen Prozess.

Rust prüft Schema, Pfade, positive Eingabegrenze, Dateilänge, JSON-Struktur,
Q-/R-/W-Identität und die Anzahl der Zweige. Alle Änderungen werden vor dem
Schreiben validiert. Fehlende Metadaten und Gebiets-Schlüssel werden wie in
Python angehängt; vorhandene Schlüssel behalten ihre Position. Andere Felder,
Arrayreihenfolgen, Unicode, beliebig große Ganzzahltexte und die Python-
Gleitkommaschreibweise bleiben erhalten. Doppelte Objekt-Schlüssel werden wie
bei `json.loads` auf den letzten Wert an der ersten Schlüsselposition reduziert,
auch verschachtelt. Das unterscheidet diese Dateinachbearbeitung vom freien
Schema-84-Texttransport, der doppelte Mitglieder bewahrt.

Python prüft exakte Bestätigungsfelder, Schema, Kennung, Pfad, positive Bytezahl,
Ausgabegrenze, tatsächliche Dateilänge, lesbares JSON-Objekt und Identität.
Compare prüft zusätzlich alle Bytes gegen den bisherigen Python-Datensatz.
Erst danach ersetzt das Staging atomar die Originaldatei. Fehler erhalten die
Originaldatei, entfernen temporäre Dateien und lassen eine erfolgreich
antwortende Session benutzbar. Eingabe und Ausgabe haben getrennte Pfade.

Die Python-Regionalpipeline liest weiterhin das vollständige Modell für die
Gebietsabfragen und ergänzt dessen Python-Dictionary. Andere Ausgabeadapter,
die Gebietsgeometrien und das Python-Orchestrieren sind nicht entfernt.
Vollständig native Publikation bleibt offen. Der native Pipelinepfad wählt den
Adapter automatisch; der Python-Pfad verwendet den bisherigen freien Schreiber.
Ein Worker mit Schema 98 ist erforderlich:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
