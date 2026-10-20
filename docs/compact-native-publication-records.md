# Veröffentlichungsabhängigkeiten statt vollständiger Gewässerdatensätze

Auf [Schema 118](native-batch-qa.md) folgt Schema 119: Ein nativer Modellbatch
schreibt die noch benötigten Adapter-Records, bevor sein Gewässerdatensatz
freigegeben wird. Die Vorbereitung in Python berechnet weiterhin den bestehenden
nativen Fingerprint und dieselben Gewässerverweise, materialisiert dafür aber
keinen vollständigen OSM-Teildatensatz mehr. Gültige Cachetreffer überspringen auch
diese neue Übergabe.

## Auswahl und Ausgabeprüfung

Die Auswahl beginnt mit den bestehenden GeoJSON-Modellwurzeln. Sie folgt den
Relationsmitgliedern zyklussicher zu Ways und deren Nodes. Dazu kommen die im
bestehenden Metadatenplan referenzierten Nodes und Ways. Sämtliche ursprünglichen
Relationen bleiben mit Tags und vollständiger Mitgliedsreihenfolge erhalten:
Hauptrelationsidentitäten und rekursive Geometrie dürfen sich nicht ändern.
Fehlende Referenzen werden nicht ergänzt. Record- und Tagreihenfolge stammen aus
dem gehaltenen nativen PBF-Datensatz.

Die Metadaten- und GeoJSON-Adapter einschließlich ihrer bisherigen Inhalts- und
Provenienzprüfungen bleiben erhalten. Auch vorbereitete QA verwendet weiterhin
denselben Finding-Decoder. Dieses Verfahren entfernt den vollständigen Export
vor dem Modellbatch, ersetzt ihn aber durch einen kleineren, modellabhängigen
Export. GeoJSON-Geometrie und Python-Modellobjekte werden weiterhin übergeben;
ein vollständig Python-freier Veröffentlichungspfad ist damit nicht erreicht.
Im ungünstigen Fall benötigt ein Modell große Teile seines ursprünglichen
Teildatensatzes; eine feste Reduktionsquote ist kein Vertrag.

## Protokoll und Besitz

`dataset_regional_model_batch` nimmt `prepare_publication: true` mit Schema 119,
`prepare_qa: true` und `include_graph: true` an. Jeder Job hat zusätzlich
`publication: {output_path, record_limit_bytes}`. Erfolgreiche Zeilen liefern unter
`publication` die bestehende Dateibestätigung nach Schema 108, ergänzt um den
zugehörigen Modell-Key. Ihre JSONL-Blöcke enthalten höchstens 4.096 Records; die
angeforderte Bytegrenze gilt zusätzlich je Block. Python prüft Pfad, Modell-Key,
Objektzahlen, Blockreihenfolge, Länge, SHA-256 und Tag-Key-Reihenfolge mit dem
bereits vorhandenen Dateileser. Ein ungültiger Export löst keinen vollständigen
Datensatzexport als Fallback aus.

Dateien werden ausschließlich neu angelegt; vorhandene Dateien und Symlinks
werden nicht überschrieben. Schreib-/Bytefehler entfernen die eigene Teildatei
und geben den Jobzustand frei. Fehler bei der anschließenden Modellübernahme
entfernen eine bereits erzeugte eigene Übergabedatei. Python besitzt je Batch ein
temporäres Verzeichnis und erfasst alle bestätigten Modell-Handles, bevor es die
erste Datei liest. Auch bei beschädigter Bestätigung räumt es alle eigenen
Modelle und Dateien auf. Der gehaltene Ergebniswert bleibt ausschließlich
`{model, graph}`; es entsteht kein neuer dauerhafter Cache oder Source-Handle.

Die Blockgrenze begrenzt einzelne Transfers, nicht den gesamten Python-Datensatz
oder Prozess-RSS. Gleichzeitig lebt höchstens der konfigurierte Batch an
Veröffentlichungsdatensätzen. Die neue native Phase heißt
`phase_seconds.publication_records`; die Builddetails erfassen Dateibytes,
Objektzahlen und Blöcke je Gewässer.

Schemas 85/86 und 118 bleiben ohne neue Option unverändert. Aktiv ist Schema 119
nur für die eigene native PBF-Vorbereitung mit nativen Fingerprints und
vorbereiteter QA bei aktiviertem Modellbatch. Compare-/Python-Referenz und
sonstige bestehende Pfade bleiben erhalten. Der produktive Standard ändert sich
nicht. `scripts/profile-native-core.py --legacy-publication-records` schaltet nur
im Messprozess zur vollständigen bisherigen Übergabe zurück; Quelle, Binärdatei,
Fingerprints und vorbereitete QA sind bei beiden Varianten gleich.

## Funktionale Prüfung

Der [Prüfnachweis](migration-proofs/full-suite-schema119-20261020.json) umfasst
12.079 Python-Tests und 79 Rust-Tests, fmt, Clippy mit `-D warnings` und den
installierten Wheel-Smoke-Test außerhalb des Repositorys. Neu sind 31 Python-
Prüfungen für kompakte Records, eine Profiler-Prüfung für Dateibytes jenseits der
100 Kurzberichtseinträge und ein Rust-Test für die Abhängigkeitsauswahl.

Acht Referenzfälle werden seriell und parallel mit vollständigen und kompakten
Records veröffentlicht; River-JSON, SVG und GeoJSON bleiben bytegleich. Ein
vollständiger PBF-Build prüft zusätzlich Standalone-SVG, Gebiete, Cache-States und
inkrementelle Wiederverwendung, während der bisherige `dataset_records`-Aufruf
verboten ist. Schreibgrenzen, vorhandene Dateien, ungültige Protokolloptionen und
beschädigte Dateibestätigungen werden mit Erhalt des Caller-Zustands und Freigabe
sämtlicher eigenen Modell-Handles geprüft. Nach Fehlern funktioniert ein Folgelauf.
Der Rust-Test deckt Relationszyklen, fehlende Referenzen, Metadaten-Ways ohne
zusätzlich benötigte Koordinaten und die ursprüngliche Record-Reihenfolge ab.
