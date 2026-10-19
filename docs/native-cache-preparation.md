# Native Cachevorbereitung vor der Python-Materialisierung

Aufbauend auf dem [Profil mit 32 Gewässern](native-core-profile.md) berechnet
Worker-Operation `dataset_regional_fingerprint` (Schema 117) Auswahl und
Schema-1-Cachefingerprint direkt auf dem gehaltenen regionalen Quelldatensatz.
Der Hash umfasst sortierte Objekt-IDs, Tags, Koordinaten, geordnete Way-Nodes
und Relationsmitglieder, ausgewählte Gewässerlinks sowie dieselben Renderoptionen,
Generator- und Backend-Fingerprints wie die Python-Referenz.

Integer-Linkschlüssel werden vor ihrer JSON-Schreibweise numerisch sortiert;
UTF-8, rekursive Schlüsselsortierung und Python-kompatible Float-Schreibweise
nutzen den vorhandenen nativen JSON-Schreiber. Der Worker behält keine zusätzliche
Hash- oder Auswahlablage. Temporäre Auswahl und Einzelobjekt-Serialisierung
werden mit dem Auftrag freigegeben; ein neuer nativer Ownership-Vertrag entfällt.

## Integration und Cachegültigkeit

Der Pfad gilt für explizit native, PBF-eigene Regionalvorbereitung mit nativer
Structural QA. Die zentrale Vorbereitung wird von Einzeljobs, Prozesspool und
nativen Modellbatches gemeinsam verwendet. Python und Compare bleiben auf dem
bisherigen Referenzpfad; zurückgestellte Sonderfälle behalten ihren unabhängigen
Review-Fingerprint. Es gibt keinen stillen Fallback nach Protokollfehlern.

Nach dem nativen Fingerprint prüft Python weiterhin State-Schema, Signatur,
Artefaktliste, tatsächliche Datei-SHA256 und Manifestgültigkeit. Nur ein gültiger
Treffer überspringt Datensatzexport und Python-Materialisierung. Fehlende oder
beschädigte Dateien führen weiter zum Neuaufbau. Änderungen an Generator,
Optionen und nativer Binärdatei invalidieren den Cache unverändert.

Ein frischer Build erhält die Auswahl zusammen mit dem Fingerprint und verwendet
sie einmal für die ohnehin nötige Materialisierung. Ein inkrementeller Treffer
erhält nur eine kleine Bestätigung mit Signatur und Quell-/Gewässeridentität.
Bei einem inkrementellen **Fehltreffer** wird die Auswahl erneut berechnet;
es gibt bewusst keinen zusätzlichen gehaltenen Auswahlcache. Die anschließende
QA-/Veröffentlichungsstrecke materialisiert bei Fehltreffern weiterhin Python-Daten.

## Kontrollierte Messung

`scripts/profile-native-core.py --python-cache-preparation` aktiviert ausschließlich
im Messprozess die bisherige Vorbereitung. Beide Varianten verwenden dieselben
Quellen, Binärdateien, Optionen und Cache-Schlüssel. Der private Referenzschalter
ist keine neue produktive CLI-Option. Frische Ausgabe und inkrementeller Folgelauf
werden je Paar getrennt gemessen; cProfile bleibt eine separate Diagnose.

Die Abnahme vergleicht öffentliche Dateien und die gespeicherten Render-Signaturen,
Cachetreffer, RPC-Mengen, Gesamtlaufzeit und abgetasteten Prozessbaum-RSS. Ein
kleinerer Transportumfang ist für sich noch kein Nachweis einer Beschleunigung.

## Funktionale Prüfung

[Lokaler Prüfnachweis](migration-proofs/full-suite-schema117-20261019.json):
12.026 Python-Tests, darunter 17 neue Tests der Cachegrenze, sowie 78 Rust-Tests.
`cargo fmt --check`, Clippy mit `-D warnings` und der Wheel-Installationstest
mit Ressourcen und CLI-Einstiegspunkten außerhalb des Repositories bestehen.
Die gezielte Teilmenge umfasst 103 Tests. Sie prüft insbesondere kompatible
Fingerprints, Unicode, negative Null und Float-Schreibweisen, numerische
Linksortierung, geordnete Nodes/Mitglieder, Inhaltsänderungen, Cacheübernahme
aus der Python-Vorbereitung, beschädigte Artefakte, Protokollbestätigungen und
unveränderten Caller-/Workerzustand bei Fehlern. Einzeljobs und Modellbatches
überspringen bei Cachetreffern nachweislich die Datensatzmaterialisierung.


## Realabnahme: 32 Gewässer in Niedersachsen

Je Variante drei Paare aus frischer Ausgabe und explizitem inkrementellem
Folgelauf, insgesamt zwölf Builds. PBF: `niedersachsen-261015.osm.pbf`,
508.022.013 Bytes, SHA256
`36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`.
Die [festgehaltene Auswahl](migration-proofs/native-core-selection-20261019.json)
enthält 32 Q-/R-/W-Identitäten und unterschiedliche Gewässertypen/Größen.
Beide Gruppen verwenden dieselben Quellen, Binärdateien und Backendoptionen:
`--jobs 1 --layout-preset metro --model-backend native --regional-backend native
--structural-qa-backend rust --areas-backend rust --native-cache-mib 6144
--native-model-batch-size 4 --native-model-workers 2`.

| Median aus drei Läufen | Python-Vorbereitung, gleiche Binärdatei | Native Vorbereitung | Änderung |
| --- | ---: | ---: | ---: |
| Frische Ausgabe, CLI-Zeit | 122,775 s | 108,962 s | −11,25 % |
| Inkrementell, CLI-Zeit | 68,164 s | 49,387 s | −27,55 % |
| Frische Ausgabe, Prozessbaum-Peak-RSS | 3.977.879.552 B | 3.833.585.664 B | −3,63 % |
| Inkrementell, Prozessbaum-Peak-RSS | 3.045.470.208 B | 3.058.655.232 B | +0,43 % |

Alle zwölf Builds liefern **dieselben 1.056 öffentlichen Dateien**, alle 32
Gewässer erfolgreich, ohne Batchfehler, Speicher-Guard oder verbliebene Stagingdateien.
Alle inkrementellen Builds haben 32 Treffer. Die 32 vollständigen Render-State-
Inhalte sind über alle sechs Paare identisch, einschließlich Signaturen und
Artefakthashes. QA und Gewässerergebnisse der sechs inkrementellen Berichte
stimmen überein; frische Modelle/Artefakte sind durch den Bytevergleich abgedeckt. Alle Worker wurden
beendet; gehaltene Daten-/Index-/Modellzähler sind vor Manifest und Shutdown null.
Die Generator- und Worker-Hashes stimmen zusätzlich mit dem vollständigen
Testnachweis überein.

Inkrementell entfallen 412 `dataset_records`-Antworten mit **123.241.343 Bytes**
und die separaten Auswahlantworten. Die 32 Fingerprint-Antworten umfassen zusammen
6.786 Bytes. Python-Materialisierung und Python-Fingerprinting entfallen vollständig;
die neue native Auswahl-/Fingerprintphase benötigt im Median 3,967 s einschließlich
RPC. Die gesamten gemessenen RPC-Antworten sinken von 164.603.482 auf 26.281.405 B;
es bleiben also andere Übergaben im Build. Bei frischer Ausgabe bleiben die
Gewässerexporte und die Python-Materialisierung von rund 11,7 s erhalten.

Nachweise: [Kontrollgruppe](migration-proofs/native-cache-control-20261019.json),
[native Gruppe](migration-proofs/native-cache-native-20261019.json),
[geprüfter Vergleich](migration-proofs/native-cache-comparison-20261019.json).
Die Gruppenberichte enthalten pro Lauf verlustfreie zlib/base64-Traces mit SHA256.
Die zwölf Trace-Hashes wurden nachgeprüft. Reproduktion mit
`scripts/profile-native-core.py --runs 3 --selection
 docs/migration-proofs/native-core-selection-20261019.json` und den oben genannten
PBF-/Worker-/osmium-Pfaden; für die Kontrollgruppe zusätzlich
`--python-cache-preparation`, jeweils eigenes neues `--work-dir` und `--report`.
Das Skript ergänzt die aufgeführten Backendoptionen selbst.

### Grenzen und nächster Kernschritt

Dies ist ein Zeitgewinn für diesen Extrakt und diese Auswahl, kein Nachweis für
Deutschland/DACH oder alle Topologien. Die Kontrollgruppe lief vor der nativen
Gruppe; die Reihenfolge war nicht randomisiert oder verschachtelt. Frische Ausgabe
bedeutet keinen erzwungen kalten Betriebssystem-Dateicache. Es liefen keine anderen
Tests oder Builds parallel zur Messung. RSS wurde im 50-ms-Raster als Summe des
Prozessbaums erfasst und kann geteilte Seiten mehrfach zählen. Inkrementell ist
**kein Speichergewinn belegt**. RPC-Zeiten enthalten native Rechnung und Transport,
nicht nur Python-CPU; Phasen dürfen nicht mehrfach als Einsparung addiert werden.
Inkrementelle Fehltreffer mit erneuter Auswahl sind kein eigener Performancefall
in diesem Trefferprofil; beschädigte Artefakte werden funktional geprüft.

Nächster Kernschritt ist QA/Veröffentlichung direkt auf der gehaltenen Quelle und
dem nativen Modell, damit auch Fehltreffer den großen Python-Datensatzadapter
überspringen können. Die kleinen Webressourcen- und Helper-Portierungen bleiben
zugunsten dieser gemessenen Kernübergabe zurückgestellt.
