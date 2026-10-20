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


## Reale Abnahme: 32 Gewässer, vier Builds

[Kontrolle](migration-proofs/compact-publication-control-20261020.json),
[modellabhängige Records](migration-proofs/compact-publication-native-20261020.json)
und [Vergleich](migration-proofs/compact-publication-comparison-20261020.json)
enthalten je einen frischen und inkrementellen Lauf pro Variante mit derselben
getesteten Quelle, Binärdatei, Auswahl, Optionen und Backend-Fingerprints. Die
Kontrolle nutzt `--legacy-publication-records`; native Fingerprints und vorbereitete
QA sind in beiden Varianten aktiv. Grundlage sind der gepinnte Niedersachsen-
Extrakt vom 15. Oktober 2026 und die bestehende gemischte
[32-Gewässer-Auswahl](migration-proofs/native-core-selection-20261019.json).

* Alle vier Builds sind erfolgreich und liefern dieselben 1.056 öffentlichen
  Dateien. Die 32 vollständigen Render-States beider Paare sind identisch; ihre
  kanonischen Hashes stehen zusätzlich im Vergleichsnachweis.
* Beide inkrementellen Läufe verwenden alle 32 Gewässer wieder. Die abschließenden
  QA-/Gewässerberichte stimmen überein; bytegleiche `river.json`-Dateien sichern die
  383 gewässerbezogenen Findings für alle vier Builds ab.
* Frisch entfallen 412 `dataset_records`-Aufrufe. Die bisherigen Record-Antworten
  mit 123.241.343 Byte werden durch **15.417.256 Byte** in 32 JSONL-Dateien ersetzt:
  **87,49 % weniger Record-Bytes** für diese Auswahl, einschließlich der jeweiligen
  Antwort-/Dateirahmung. Die entfallenen Requests mit den Objekt-IDs sind in dieser
  Quote nicht mitgerechnet; sämtliche RPC-Bytes stehen separat im Vergleich.
* Die Dateien enthalten zusammen 134.774 Nodes, 8.222 Ways und 3.552 Relationen in
  120 geprüften Blöcken. Diese neuen Dateibytes werden ausdrücklich mitgemessen;
  der Transport ist nicht auf null gesunken. Inkrementell gibt es in beiden
  Varianten weder vollständige Record-RPCs noch neue Übergabedateien.
* Alle vier verlustfreien Mess-Traces wurden nach Dekompression per SHA-256
  geprüft. Vor Manifest/Shutdown sind sämtliche gehaltenen Zähler null, alle
  Worker beendet, keine Speicherwache ausgelöst und keine Staging-Reste vorhanden.

Zeit-/Speicherwerte sind **Einzelmessungen (n = 1 je Variante und Modus)**:

| Modus | Kontrolle | Modellabhängige Records | Prozessbaum-RSS Kontrolle / neue Variante |
| --- | ---: | ---: | ---: |
| Frische Ausgabe | 103,005 s | 89,196 s | 3.819.286.528 / 3.573.125.120 B |
| Inkrementell | 49,200 s | 48,122 s | 3.048.886.272 / 3.056.820.224 B |

Die Werte sind kein statistisch abgesicherter Gesamtzeit-/Speichergewinn. Die
Kontrollgruppe lief zuerst; die Reihenfolge wurde nicht randomisiert. Es wurde
kein kalter Betriebssystem-Dateicache erzwungen, und während der Messung liefen
keine weiteren Tests oder Builds. Inkrementell ist diese Record-Übergabe bei
beiden Varianten ohnehin inaktiv. Der abgetastete RSS kann gemeinsam genutzte
Seiten mehrfach zählen; insbesondere ist kein inkrementeller Speichergewinn
belegt. Die Abnahme gilt für diese Auswahl und ersetzt keine vollständige
Harz-/Deutschland-Abnahme. Frühere Messungen anderer Ausführungsumgebungen sind
kein Zeitvergleich für diese Läufe.

Die nächste Grenze bleibt die Geometrieübergabe an Rust sowie die Rekonstruktion
von Python-Modellobjekten. Explizit zurückgestellte Fälle, Compare-/Referenzpfade
und Builds ohne diese native Batchvorbereitung behalten ihre bisherigen Verträge.
