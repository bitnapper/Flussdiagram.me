# Gemeinsame Datenquellen für Python und Rust

Die produktiven Rust-Algorithmen und die unabhängigen Python-Referenzalgorithmen
bleiben getrennt. Deklarative Daten werden hingegen gemeinsam gepflegt:

| Quelle | Inhalt | Verbraucher |
| --- | --- | --- |
| `src/riverfahrplan/resources/diagram-paint.json` | Symbolpfade, Kreisradien, Musterparameter, Ereignis-/Gewässer-/Astbezeichnungen und radiale Grundfarben | Python-SVG-Verträge und Renderer; Rust-SVG-/Layoutmodule |
| `src/riverfahrplan/styles/radial.css` | Radiales Stylesheet einschließlich Hell-/Dunkelfarben | Python- und Rust-Radialrenderer |
| `src/riverfahrplan/resources/water-feature-rules.json` | Fließgewässertypen, Hauptlauf-Connectoren, Katalogausschlüsse, Ausschluss-Tags für ungetaggte Geometrie, Fließgewässerflächen und Bauwerksregeln | Python-Auswahl/Klassifikation; native Auswahl, Graph-, Anschluss- und Seitennetzklassifikation |

Python lädt diese Paketressourcen über `importlib.resources`. Die JSON-Dateien
und das radiale CSS sind Bestandteil des Wheels; es werden dafür keine
Graph- oder Referenzrenderer-Module importiert. Rust liest dieselben Dateien
über `include_str!` beim Kompilieren ein. Das installierte Binary benötigt
weder diese Quelldateien noch Python zur Laufzeit. Es gibt keine separat
handgepflegten Rust-Kopien der Tabellen.

Die Strukturregeln und weitere bestehende Standardkonfigurationen werden
weiterhin mit `scripts/export-native-defaults.py` in `native-defaults.json`
exportiert. Das ist ein abgeleiteter Installations-Snapshot, keine zweite
manuell zu pflegende Quelle. Nach Änderungen an den exportierten Regeln muss
dieser Snapshot neu erzeugt werden. Für Änderungen an eingebetteten Ressourcen
ist ein Rust-Neubau erforderlich. Die Fluss-Standardfarben bleiben in
`styles/default.css`; auch dieses CSS geht in den generierten Snapshot ein.
Die gemeinsamen JSON-Ressourcen sind außerdem Teil des Python-Generator-
Fingerprints, damit Änderungen daran inkrementelle Ergebnisse invalidieren.

## Grenzen der Zusammenführung

Gemeinsame Daten bedeuten nicht gemeinsame Entscheidungsalgorithmen:
`python` bleibt Referenz, `compare` vergleicht beide Implementierungen und
der native Build läuft vollständig in Rust. Insbesondere bleiben Graphaufbau,
Hydrologie, Layout und Publikation getrennt prüfbar. Unterschiedliche Kontexte
werden ausdrücklich abgebildet: Ein Druckrohr ist nur als Hauptlauf-Connector
zulässig; Fischpässe gehören nicht in den Fließgewässerkatalog. Ein radiales
Diagramm verwendet nur für seine bisher unterstützten vier Wasserflächentypen
eine spezielle Typbezeichnung.

`model_finalize.through_source_indices` führt im Backend `rust` keine
Python-Referenzauswahl mehr aus. Der Adapter prüft Antwortschema, Indizes,
vollständige Zugehörigkeit der ausgewählten Relation, Namen und gerichtete
Anschlüsse. Auswahl und Mehrdeutigkeit entscheidet Rust. Erst `compare` führt
zusätzlich die unabhängige Python-Auswahl aus.

Die Umstellung verändert keine Gewässerklassifikation, Farbwerte, Symbolgeometrien
oder öffentlichen SVG-Identitäten. Die vorhandenen Referenzfunktionen und
Backend-Optionen bleiben verfügbar.
