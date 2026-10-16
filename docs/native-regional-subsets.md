# Gehaltene regionale Auswahl und Teilmengen

Eine native Region kann einmal importiert, einmal indiziert und für mehrere
Flüsse wiederverwendet werden. Neue Worker-APIs:

- `dataset_regional_index(key)`: wiederverwendbare Nachbarschafts-, Identitäts-,
  Relations- und räumliche Kandidatenindizes für einen vorhandenen Datensatz.
- `dataset_regional_select(key, river_id)`: geordnete Node-/Way-/Relations-IDs.
- `dataset_regional_subset(key, river_id, save_as=...)`: typisierte gehaltene
  Teilmenge, direkt für die bestehenden Modellstufen nutzbar. Es werden keine
  OSM-Rohdaten aus Python an diese Teilmengenoperation übertragen.

Die Auswahl folgt der bisherigen regionalen Logik: Hauptrollen, drei
Nachbarschaftsstufen, Wasserflächen, Brücken, Bauwerksrelationen, gerichtete
Ausleitungen, Transferhinweise, Wasserflächengrenzen und explizite Relations-
knoten. Rekursive Mitglieder, Zyklen und fehlende Geometrie bleiben erhalten.

Die CPython-kompatiblen ID-Mengen bewahren die bisherige Einfügungs- und
Iterationsreihenfolge. Räumliche Indizes verwenden dieselbe GEOS-STRtree mit
gleicher Einfügungsreihenfolge und Knotenkapazität; dadurch bleibt auch die
Kandidatenfolge bei kollidierenden IDs erhalten. Jeder gehaltene GEOS-Index
besitzt Kontext, Item-Speicher und Geometrien. Beim Freigeben wird zuerst der
Baum, dann die Geometrie und zuletzt der Kontext zerstört; selbstreferenzielle
Rust-Borrows sind nicht nötig.

Indizes sind an ihren Datensatzhandle gebunden. Wiederholtes Vorbereiten mit
demselben GEOS-Vertrag verwendet sie wieder. Erfolgreicher Datensatzersatz
oder Drop entfernt die alten Indizes. Index-, Modell- und Datensatzschätzungen
teilen ein Speicherbudget; fehlgeschlagene Vorbereitung/Teilmengenbildung
verändert weder Region noch vorhandenes Ziel. Zusätzliche Statistikfelder
zeigen Anzahl und geschätzte Bytes gehaltener regionaler Indizes. Die
Schätzung enthält konservative Zuschläge für GEOS-Strukturen und ist keine
exakte physische RAM-Grenze. Große Regionen brauchen ein bewusst gewähltes
`cache_limit_bytes`; der allgemeine 256-MiB-Standard bleibt bestehen.

## Integrationsgrenze

Der vorhandene Regional-Treiber wird in diesem Schritt nicht umgestellt.
Katalog, Fingerprints/Cache, QA-/Export-Komposition und Jobkoordination laufen
weiter auf dem bisherigen Pfad. Diese APIs sind der vorbereitende Baustein
für native serielle Verarbeitung; eine RAM- oder Geschwindigkeitsverbesserung
des vollständigen Regional-Builds wird nicht behauptet. Python bleibt Standard.

## Lokale Abnahme

834 erweiterte Release-Tests einschließlich 63 neuer regionaler Fälle und
40 Rust-Tests bestehen; ebenso rustfmt und Clippy mit `-D warnings`.
Die gesamte Python-Suite wurde nicht erneut ausgeführt.

Der echte Niedersachsen-Auszug vom 15.10.2026 wird einmal nativ importiert:
2.967.300 Nodes, 432.634 Ways und 8.516 Relationen. Danach werden dieselben
Indizes für drei Flüsse verwendet:

| Fluss | Nodes | Ways | Relationen |
| --- | ---: | ---: | ---: |
| Elbe (Q1644) | 415.114 | 21.764 | 879 |
| Oker (Q701512) | 84.778 | 4.849 | 491 |
| Mühlengraben (Q89992007) | 3.800 | 134 | 21 |

Alle geordneten ID-Listen und sämtliche Modellfelder stimmen mit Python
überein. Je Fluss sind `river.json`, SVG und GeoJSON bytegleich zu einem
frischen Python-Pipeline-Lauf mit identischen Optionen: insgesamt neun Dateien.
Die bestehenden QA-/Exportadapter erhalten dabei gespeicherte Python-Teilmengen;
der native Modellpfad arbeitet auf seinen eigenen gehaltenen Teilmengen.
Regionale Gebietszuordnung, Katalog und Manifest liegen außerhalb dieses Tests.
Deshalb sind diese neun Dateien kein Nachweis eines vollständigen Regional-Builds.

Nach Freigabe der Teilmengen bleibt die Region samt Index unverändert; nach
Freigabe der Region melden die Statistiken null gehaltene Datensätze und Indizes.
Zeit-/RSS-Werte sind reine Diagnostik: Referenzberechnung und Artefaktvergleich
gehören zum Szenario, beim Start liefen zusätzlich Rust-Tests. Daraus folgt
keine Aussage über einen End-to-End-Leistungs- oder RAM-Gewinn.

Eingabe-, Quell- und Artefakthashes sowie die genauen Grenzen stehen im
[Nachweis](migration-proofs/niedersachsen-regional-subsets-20261016.json).
GitHub-CI ist auf Nutzerwunsch keine Abschlussbedingung.

Die anschließende Einbindung dieser APIs in den seriellen Regional-Treiber ist
in [native-regional-driver.md](native-regional-driver.md) beschrieben.
