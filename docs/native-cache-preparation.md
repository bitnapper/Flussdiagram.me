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
