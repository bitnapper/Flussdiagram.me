# GeoJSON vor Freigabe des nativen Batch-Datensatzes

Auf [Schema 119](compact-native-publication-records.md) baut Schema 120 auf:
Der Modellbatch berechnet die GeoJSON-Datei direkt aus den nativen Records und
dem fertiggestellten Modell. Die bisherige Veröffentlichung hat dafür zunächst
Geometriewurzeln aus Rust gelesen, aus dem Python-Datensatz einen Geometrieauftrag
zusammengestellt und diesen vollständig an Rust zurückgeschickt.

## Daten und Ausgabe

Die native Geometrieauswahl verwendet dieselbe zyklussichere Abhängigkeitsauflösung
wie die kompakten Veröffentlichungs-Records. Nodes und Ways folgen der ursprünglichen
Datensatzreihenfolge, sämtliche Relationsidentitäten und Mitglieder bleiben erhalten.
Fehlende Referenzen werden nicht ergänzt. Ein typisierter Adapter führt die nativen
Records dem bestehenden GeoJSON-Algorithmus und Serializer zu; es wird kein neuer
Geometriealgorithmus eingeführt.

Python liest die erzeugte Datei mit der bisherigen Bytegrenze und dem bestehenden
Decoder: Schema, Identität, Hauptlaufreihenfolge, Bounding Box, Geometrietypen,
Objektidentitäten und Koordinatenherkunft werden weiterhin geprüft. Hinzu kommen
die Bindung an den bestätigten Modell-Key und ein SHA-256 der vorbereiteten Datei.
Compare verwendet weiterhin die unabhängige Python-Referenz und den Bytevergleich.
Fehler führen nicht zu einem erneuten Geometrieauftrag oder stillen Fallback.

Erst die geprüften Bytes werden über das vorhandene Staging-Verfahren veröffentlicht.
Ein vorhandenes öffentliches Artefakt bleibt bei Fehlern erhalten. Die kompakten
OSM-Records für Metadaten/Provenienz und die Python-Modellrekonstruktion bleiben
erforderlich. Auch die fertige GeoJSON-Datei wird weiterhin in Python gelesen und
geprüft; der Schritt entfernt die Geometrie-Rückübertragung, nicht sämtliche
Rust→Python-Daten oder die Python-Veröffentlichungssteuerung. Für die atomare
Veröffentlichung werden die geprüften Dateibytes in die Ausgabestagingdatei kopiert;
diese zusätzliche Dateiarbeit muss in die Gesamtmessung eingehen.

## Vertrag und Besitz

`dataset_regional_model_batch` erhält `prepare_geojson: true` mit Schema 120,
`prepare_publication: true`, `prepare_qa: true` und `include_graph: true`. Jeder
Job ergänzt seine `publication` um `geojson_output_path`. Die vorhandene
`record_limit_bytes`-Grenze begrenzt außerdem die gesamte vorbereitete GeoJSON-Datei.
Ohne neue Option bleiben Schemas 85/86/118/119 und die bisherigen Wege erhalten.

Eine erfolgreiche Zeile enthält `geojson: {key, file, sha256}`. `file` entspricht
der bestehenden Bestätigung nach Schema 92 mit Gewässer-ID, Pfad und Bytezahl.
Die neue native Phase heißt `phase_seconds.geojson`; die Builddetails erfassen
die vorbereitete Dateigröße separat. Gehaltene Ergebnisse enthalten weiter nur
`model` und `graph`; es entsteht kein dauerhafter GeoJSON- oder Dataset-Handle.

Vorhandene Dateien und Symlinks am angeforderten Vorbereitungspfad werden nicht
ersetzt. Schreibfehler räumen eigene Teildateien auf. Fehler nach erfolgreicher
Record-/GeoJSON-Erzeugung entfernen die eigenen Übergabedateien und geben den
Jobzustand frei, auch bei fehlgeschlagener Übernahme eines parallelen Ergebnisses.
Python erfasst alle bestätigten Modelle vor der Dateiverarbeitung und räumt seine
temporären Verzeichnisse und Modell-Handles auch bei ungültigen Ergebnissen auf.

Aktiv ist die Vorbereitung nur zusammen mit der nativen kompakten PBF-Batch-
Veröffentlichung. Standardbackends sowie Python-/Compare-Referenz bleiben erhalten.
`scripts/profile-native-core.py --legacy-geojson-handoff` aktiviert ausschließlich
im Messprozess die vorherige Übergabe mit derselben Quelle, Binärdatei, kompakten
Records, QA und denselben Cachefingerprints.

## Gezielte Prüfung

Der [vollständige Prüfnachweis](migration-proofs/full-suite-schema120-20261020.json)
umfasst 12.121 Python-Tests, 79 Rust-Tests, fmt, Clippy mit `-D warnings` und den
installierten Wheel-Smoke-Test außerhalb des Repositorys. Quelle und Binärdatei
werden vor den realen Messungen gegen die getesteten Fingerprints abgeglichen.

116 gezielte Tests umfassen 42 neue GeoJSON-Prüfungen sowie die bisherigen
kompakten Records, vorbereitete QA und den Profiler. Acht Referenzfälle werden
seriell und parallel gegen den bisherigen nativen Dateiadapter und die unabhängige
Python-Referenz geprüft. Der neue Weg darf weder Geometriewurzeln anfordern noch
einen Python-Geometrieauftrag erzeugen oder den bisherigen Datei-RPC verwenden.
Ein vollständiger PBF-Build prüft zusätzlich Artefakte, QA, Cache-States und
inkrementelle Wiederverwendung.

Fehlerprüfungen decken falschen Modell-Key, Hash, Bytezahl, Schema, Gewässer-ID,
Pfad, fehlende Dateien, fremde Koordinaten und Compare-Abweichungen ab. Das vorige
öffentliche Artefakt bleibt erhalten. Native Dateigrenzen und vorhandene Dateien
führen zur Freigabe des Jobzustands; falsche Protokolloptionen erzeugen keine
Dateien. Ein fehlerhaftes erstes Ergebnis lässt spätere Modelle weiterlaufen,
sämtliche eigenen Zustände werden freigegeben und ein Folgelauf funktioniert.
