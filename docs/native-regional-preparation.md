# Native Regionalvorbereitung ohne vollständige Python-OSM-Region

Der native PBF-Einstieg kann Katalog, Way-Identitäten und Strukturprüfung
jetzt aus der gehaltenen Rust-Region vorbereiten. Dazu wird die native
Strukturprüfung ausdrücklich ausgewählt:

```sh
riverfahrplan-regional-build --pbf-input niedersachsen.osm.pbf \
  --output dist-native --jobs 1 --model-backend native --regional-backend native \
  --structural-qa-backend rust --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry
```

Die neue CLI-Option `--structural-qa-backend` bietet `python`, `rust` und
`compare`; `python` bleibt Standard. Der Benchmark-Treiber unterstützt und
protokolliert dieselbe Option. Native Vorbereitung setzt einen CLI-Build aus
PBF oder einen API-Aufruf mit `dataset=None`, nativen PBF-Pfaden und denselben
Backend-Einstellungen voraus. Ein übergebener Python-Datensatz bleibt im
Besitz des Aufrufers. `python` und `compare` behalten die bisherige vollständige
Python-Vorbereitung; `compare` vergleicht die gehaltene native QA weiterhin
mit dieser Referenz. Es gibt keinen stillen Rückfall bei nativen Fehlern.

## Datenhaltung

Die lesende Operation `dataset_catalogue` gruppiert direkt die gehaltenen
Nodes, Ways und Relationen. Sie verwendet die bereits portierten Regeln für
Relationen, verschachtelte Mitglieder, Way-Identitäten, fehlende Geometrie und
Segmentreihenfolge. Tags und Way-Knotenfolgen werden ausgeliehen. Die
Geometrieerzeugung wird mit dem bestehenden Standalone-Katalog geteilt.
Zurück kommen der Katalog und die Zuordnung der Way-only-Komponenten.
Python validiert die Antwort und stellt die bisherige Reihenfolge der
Dokumentschlüssel für bytegleiche Publikation her.

Rust-Tags besitzen eine kanonische Schlüsselreihenfolge. Um die bisherige
Reihenfolge der Metadaten zu erhalten, liest Python zusätzlich den gefilterten
OSM-XML-Strom und speichert Tag-Schlüssel. Dabei werden keine regionalen
`OsmNode`-, `OsmWay`- oder `OsmRelation`-Objekte und keine Koordinaten oder
Mitgliedslisten aufgebaut. Innerhalb eines Extrakts gelten die bisherigen
Tag-Mergeregeln; ein späterer Extrakt ersetzt das frühere Objekt vollständig.
Ein leerer oder kanonischer Ersatz entfernt eine alte Reihenfolgeausnahme.
Nach jedem Extrakt bleiben nur nichtkanonische Schlüsselfolgen erhalten.

Der Strom ist kein konstanter Speicherverbrauch: während eines Extrakts
werden die Schlüssel der getaggten Objekte für deren Mergeregeln gehalten.
Die Region wird außerdem weiterhin einmal nativ und einmal für diesen
XML-Schlüsselstrom gelesen. Kataloggeometrien, separat geladene Gebietsgrenzen,
Fingerprints, Reihenfolgeausnahmen und gezielte Adapterdatensätze bleiben in
Python. Große Publikationssichten können weiterhin viel Speicher benötigen.
Native Regionalbuilds bleiben seriell.
Die Katalogantwort wird als zusammenhängende Worker-Antwort übertragen; die
bestehende Antwortgrenze von standardmäßig 512 MiB gilt weiterhin.

Die erste vollständige Python-OSM-Region entfällt in diesem expliziten Modus.
Die späteren Flussmodelle, begrenzten Adapterexporte und die Freigabe der
nativen Region vor globaler Publikation folgen dem Ablauf aus #442/#443.
Die Metriken enthalten `native_catalogue_seconds` und
`tag_order_scan_seconds` neben Import- und Indexzeiten.

## Lokale Prüfung

Die neuen Tests vergleichen Katalogwerte und JSON-Schlüsselreihenfolgen,
Way-Identitäten, komplette Fixture-Publikationen mit Gebietszuordnung,
überlappende PBFs, Tag-Reihenfolgen und inkrementelle Wiederverwendung. Sie
verbieten im neuen Einstieg den vollständigen Python-PBF-Loader sowie die
Python-Katalog- und Identitätsberechnung und prüfen leere regionale
Python-Dictionaries vor den Flussjobs. Fehler bei der Schlüsselaufnahme
räumen eigene native Handles auf und erhalten fremden Sitzungszustand.
Auch CLI-Einstieg, Antwortvalidierung und Benchmark-Weitergabe werden geprüft.

386 gezielte Python-Tests bestehen im gemeinsamen Prüflauf. Zusätzlich
bestehen drei parametrisierte Benchmark-Weitergaben (mit einer Wiederholung
des bereits geprüften Standardfalls). 40 Rust-Tests, rustfmt und Clippy für
alle Targets mit `-D warnings` bestehen. Die vollständige Python-Suite wurde
nicht erneut ausgeführt. GitHub-CI ist keine Abschlussbedingung.

## Reale Niedersachsen-PBF

Frische, aufeinanderfolgende Python- und native CLI-Builds verwenden dieselbe
Geofabrik-PBF vom 15.10.2026 und erzeugen Elbe, Oker und Mühlengraben ohne
Wiederverwendung oder Fehler. Der Katalog enthält 12.089 Gewässer. Alle 475
veröffentlichten Dateien sind bytegleich, einschließlich Gebietszuordnung,
Wasserflächen, Kacheln und Objektindex. Berichte und Backend-Cachezustände
sind vom Bytevergleich ausgenommen; die fachlichen Berichtsfelder stimmen
überein. Nicht alle 12.089 Diagramme wurden berechnet.

| Frischer Einzellauf | CLI-Zeit | Peak-RSS des Python-Hauptprozesses |
| --- | ---: | ---: |
| Python | 86,79 s | 3.019,92 MiB |
| Native Vorbereitung und Modelle | 103,26 s | 1.859,89 MiB |

Der Hauptprozesswert schließt Rust- und osmium-Kinder aus und ist kein
Gesamt-RAM-Vergleich. Der ergänzende Prozessbaum-Sampler konnte die Prozesse
in den verschachtelten PID-Namespaces nicht zuordnen; seine unplausiblen
RSS-Werte werden verworfen. Es gibt keinen verwertbaren Prozessbaum-Peak.
Beide Builds beenden sich ohne Speicherschutzabbruch. Während der Läufe
laufen keine anderen Builds oder Tests.

Der native Katalog benötigt 3,44 s, der Schlüsselstrom 26,01 s. Die native
Vorbereitung baut die vollständigen Python-OSM-Dictionaries nicht mehr auf.
Der native Lauf bleibt in diesem Paar dennoch langsamer. Einzelwerte und
unterschiedliche Cache-/Allocatorbedingungen erlauben keine allgemeine
Zeit- oder Gesamt-RAM-Aussage. Eingabe-, Quell-, Worker- und Artefakthashes,
CLI-Argumente, Prüfumfang und die verworfene Messung stehen im
[Nachweis](migration-proofs/niedersachsen-native-preparation-20261017.json).
