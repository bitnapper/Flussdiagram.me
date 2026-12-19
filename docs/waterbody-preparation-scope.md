# Eingabe der Vorbereitung stehender Gewässer begrenzen

Nach dem Publikationsexport (Schema 108) verwendet die Vorbereitung stehender
Gewässer weiterhin den Schema-54-Adapter. Dessen Anfrage enthielt bisher alle
Nodes, Ways und Relations der Python-Publikationsansicht einschließlich der
Tags aller Flusswege.

Der Adapter begrenzt diese erneute Übertragung nun auf die Objekte, die der
bestehende Algorithmus liest:

- Multipolygon-Relationen für stehende Gewässer;
- deren Mitgliedswege aller Rollen, geschlossene eigenständige Wasserflächen
  und die Wege der ausgewählten Flussgeometrien;
- die vorhandenen Knoten dieser Wege, jeweils in ursprünglicher Reihenfolge.

Fehlende Mitglieder und Knoten werden nicht ergänzt. Auch unvollständige
Multipolygone bleiben enthalten: Sie unterdrücken weiterhin ihre als Fläche
getaggten Mitgliedswege. Wege mit unbekannter Mitgliedsrolle bleiben enthalten,
weil der native Algorithmus ihre Vollständigkeit vor dem Polygonaufbau prüft.
Verschachtelte Relationen werden weiterhin nicht rekursiv erschlossen.

Nicht als stehendes Gewässer klassifizierte Wege liefern nur ihre Knoten für
den Kontaktnachweis. Ihre Tags werden als leeres Objekt übertragen. Die
Klassifikation bleibt dadurch negativ; vollständige Tags möglicher
Wasserflächen bleiben für die Ausgabe und Provenienzprüfung erhalten.
Quellobjekte werden weder verändert noch kopiert. Die vorübergehende Ansicht
enthält zusätzliche Dictionaries und ID-Sets mit Referenzen auf Quellobjekte.

Ohne ausgewählte Flussgeometrie werden keine OSM-Objekte übertragen. Die
Referenzberechnung im Compare-Modus verwendet unverändert die ursprüngliche
Python-Datenquelle. Antwortprüfung und Wiederherstellung der Metadatenreihenfolge
bleiben unverändert.

Das Workerprotokoll und der Rust-Code ändern sich nicht. Ein Worker-Neubau ist
für diese Änderung nicht erforderlich. Die globale Python-Publikationsansicht
und ihr Dateiexport bleiben bestehen. Der Folgeschritt
[Vorbereitung aus der gehaltenen Quelle](retained-waterbody-preparation.md)
ergänzt Schema 109 und gibt diese Python-Ansicht nach der Gebietszuordnung frei.

## Prüfungen

Die neuen Vergleiche führen die verkleinerte Anfrage, die bisherige vollständige
Anfrage und die Python-Referenz am selben Datensatz aus. Sie prüfen auch
Ausgabe-Reihenfolge, unveränderte Quelldaten und die Anfragegröße. Die
Grenzfälle umfassen Inseln, geteilte Außenringe, unvollständige Mitglieder,
unbekannte Rollen, String-Referenzen, nicht endliche Koordinaten,
Randberührungen und fehlende ausgewählte Geometrien.

136 relevante Python-Tests mit dem gebauten Release-Worker bestehen. Darin
vergleichen drei vollständige synthetische Builds jeweils 297 öffentliche
Dateien bytegleich mit der bisherigen vollständigen Anfrage. Private
Cachedateien sowie Buildberichte und Laufzeitmetriken sind aus diesem
Dateivergleich ausgenommen. Die vollständige Python-Suite wurde nicht ausgeführt.

| Synthetische Eingabe | Bisherige Anfrage, Bytes | Neue Anfrage, Bytes |
| --- | ---: | ---: |
| Fluss und eigenständiger See | 1.506 | 1.452 |
| Fluss und See-Multipolygon | 1.673 | 1.619 |
| Zusätzlich unbeteiligte OSM-Objekte | 43.215 | 1.452 |
| Keine ausgewählte Flussgeometrie, mit unbeteiligten Objekten | 42.843 | 631 |

Gezählt ist der UTF-8-JSON-Anfrageinhalt des Adapters, ohne Prozessrahmung.
Die beiden kleinen vollständigen Eingaben sparen 3,586 beziehungsweise
3,228 Prozent; die größeren Einsparungen betreffen gezielt hinzugefügte
unbeteiligte Objekte und sind kein regionaler PBF-Benchmark.

Reproduzieren aus dem Repository-Hauptverzeichnis:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
PYTHONPATH=src:tests python scripts/check-waterbody-preparation-scope.py
FLUSSDIAGRAMME_TEST_RUST_COMMAND=rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  PYTHONPATH=src python -m pytest -q tests/test_waterbody_preparation_scope.py \
  tests/test_connected_waterbodies_rust.py tests/test_connected_waterbodies.py \
  tests/test_waterbody_radial.py
```

Messungen in `migration-proofs/waterbody-preparation-scope-20261019.json`
betreffen synthetische Adaptereingaben. Sie belegen keine Verbesserung von
Gesamtlaufzeit oder Spitzen-RSS eines regionalen PBF-Builds. Eine neue
Niedersachsen-Abnahme mit der gepinnten PBF wurde hier nicht ausgeführt.
