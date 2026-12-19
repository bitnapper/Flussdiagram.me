# Serieller nativer Regionalmodell-Batch

Eine geordnete Flussliste kann mit einem einzigen Worker-Aufruf ausgewählt und
vollständig modelliert werden. Die Rust-Operation `dataset_regional_model_batch`
(Schema 85, unveränderte Frame-Version 1) führt je Fluss Auswahl, Graph/Hauptpfad,
Merkmale, Verbindungen, Transfers, Seitennetze, Zweige und Finalisierung aus.
Python übergibt gemeinsame Laufzeit-/Regelverträge und übernimmt danach die
Ergebnisse. Es steuert die einzelnen Modellphasen nicht mehr.

Dies ist die erste Batch-Schnittstelle für die Regional-Orchestrierung.
`flussdiagramme-regional-build` verwendet standardmäßig seinen bisherigen Ablauf;
experimentell kann die [Website-Integration](native-regional-model-batch-site.md)
mit `--native-model-batch-size N` und `--jobs 1` zugeschaltet werden.
Der neue Exporter erzeugt neutrale Modelle und optional Graphen, keine Website,
SVGs oder Publikationsartefakte. Python bleibt der Standardpfad.

## Benutzung

Der Worker muss neu gebaut werden; ein Worker aus #451 kennt diese Operation
noch nicht:

```bash
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
python -m flussdiagramme.native_batch \
  --pbf-input niedersachsen.osm.pbf \
  --river-id Q1644 --river-id Q701512 --river-id Q89992007 \
  --rust-command ./rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --output-dir ./native-models
```

Nach einer erneuten Paketinstallation steht auch
`flussdiagramme-native-model-batch` zur Verfügung. `osmium` muss im PATH liegen
oder über `--osmium-command` angegeben werden. Mehrere `--pbf-input` werden in
einer nativen Region importiert. Es entsteht kein vollständiger Python-OSM-Datensatz.
Der native Katalog liefert die Identitäten synthetischer Way-Flüsse für Links;
berücksichtigt werden nur angeforderte Identitäten.

`--include-graph` exportiert zusätzlich den neutralen nativen Graphvertrag.
Dateien heißen nach ihrer Anforderungsposition `0001-river.json`, optional
`0001-graph.json` usw. Doppelte Fluss-IDs sind zulässig und behalten ihre Position.
Der Bericht ordnet Dateien und Fluss-IDs einander zu.

Das Ausgabeverzeichnis darf noch nicht existieren. Die Ausgabe wird zunächst
in einem temporären Nachbarverzeichnis erzeugt und nach Abschluss umbenannt.
Einzelne Modellfehler ergeben einen Bericht und alle erfolgreichen Modelle;
Infrastruktur-/Import-/Protokoll-/Timeoutfehler brechen den Export ab und
veröffentlichen kein Teilverzeichnis. Es gibt keine automatische Wiederholung.

## Fehler und Feedback

`batch-report.json` enthält je angefordertem Fluss `status`, die
Modellphasenzeiten in Sekunden und bei Fehlern `error.phase` sowie
`error.message`. Ein fehlender Fluss stoppt spätere Flüsse nicht. Exitcode 0
bedeutet alle Modelle erfolgreich, Exitcode 1 bedeutet mindestens einen
Flussfehler. CLI-Eingabefehler liefern Exitcode 2; Infrastrukturfehler erscheinen
als Ausnahme auf stderr und liefern einen von null verschiedenen Exitcode.

Für eine Fehlermeldung den verwendeten Aufruf, die Fluss-ID und den passenden
Berichtseintrag schicken; bei einem Abbruch stderr mitgeben. Eine alte
Berichtsdatei wird nicht überschrieben.

## Zustands- und Budgetvertrag

- Die Operation benötigt einen bereits importierten, indizierten Regionaldatensatz.
- `jobs` enthält bis zu 1024 Objekte mit `river_id` und `save_as`.
  Die Liste darf leer sein. Reihenfolge und Duplikate von Fluss-IDs bleiben erhalten.
- Ergebnisnamen sind neu und eindeutig. Auch die internen Namen
  `<save_as>:dataset` werden vor **allen** Berechnungen gegen vorhandene und
  spätere Jobnamen geprüft. Eine von dieser Vorprüfung abgelehnte Anfrage
  überschreibt keine vorhandenen Handles.
- Gemeinsame Konfigurationsstrukturen werden vorab geprüft. Semantische
  Modell-/Laufzeitfehler werden anschließend als Flussfehler mit Phase gesammelt.
- Erfolgreiche Ergebnisse halten nur `model` und auf Wunsch `graph`; alle
  Zwischenzustände und Flussdatensätze werden freigegeben. Die regionale Quelle
  und fremde Handles bleiben erhalten. Bei Fehlern entfällt auch das Ergebnis.
- Die Antwort enthält kleine Jobberichte und bei Erfolg den gehaltenen Schlüssel
  und dessen JSON-Bytezahl. Modelle werden separat mit `get` abgerufen. Der
  API-Aufrufer besitzt erfolgreiche Handles und muss sie mit `drop` freigeben.
- Region, Index, temporärer Fluss, Modellzustände und erfolgreiche Ergebnisse
  zählen zum vorhandenen Haltebudget. Ergebnisse früherer Jobs belegen Budget
  für spätere Jobs. Bei Überschreitung wird der betroffene Fluss als Fehler
  gesammelt; er wird nicht automatisch wiederholt. Nach Freigabe erfolgreicher
  Ergebnisse kann die unveränderte Region weitere Anfragen bearbeiten.
- `--native-cache-mib` setzt dieses Budget (Standard 2048 MiB). Es ist keine
  Prozess-RSS-Grenze: temporäre Berechnungsallokationen, JSON-Übertragung und
  Allocatorseiten können zusätzlich Speicher benötigen.
- `--batch-size` begrenzt gemeinsam gehaltene Ergebnisse im CLI (Standard 8,
  Bereich 1–1024). Kleinere Batches lassen früher wieder Ergebnisbudget frei.
  Der CLI verarbeitet Batches nacheinander. Innerhalb einer Anfrage ist
  [begrenzte Modellparallelität](native-model-parallel.md) optional verfügbar.
- `--timeout` gilt pro Import-/Katalog-/Indexaufruf und für einen **ganzen**
  Batch-Aufruf (Standard 1800 Sekunden), nicht pro Fluss. Die bestehende
  Session beendet bei Timeout den Worker samt Kindern. Ein unterbrochener Batch
  liefert keine abrufbaren Teilergebnisse. `get` verwendet das bestehende
  Session-Zeitlimit von 300 Sekunden; Frame-/Antwortlimits bleiben wirksam.

Beispiel für einen caller-owned Worker mit vorbereiteter Region:

```python
jobs = [
    {"river_id": "Q1644", "save_as": "elbe-model"},
    {"river_id": "Q701512", "save_as": "oker-model"},
]
report = session.dataset_regional_model_batch("region", jobs)
for item in report["jobs"]:
    if item["status"] == "ok":
        key = item["retained"]["key"]
        try:
            model = session.get(key, pointer="/model")
        finally:
            session.drop(key)
```

Die Konfiguration wird aus derselben Python-Funktion wie die bisherigen
Stufenaufrufe gebildet. Insbesondere erhält wie im bisherigen nativen
Modelleinstieg erst die Finalisierung die optionale Way-/Fluss-Linkzuordnung.

## Prüfung und nächste Grenze

Die Batch-Tests vergleichen sämtliche Referenzfixtures gegen die bestehende
native Stufenkette, jeweils mit und ohne Graph. Sie prüfen außerdem Fehler
zwischen erfolgreichen Jobs, jede Modellphase, vorab kollidierende Schlüssel,
Budgeterschöpfung mit anschließender Wiederverwendbarkeit, einen einzigen
Modell-RPC für mehrere Flüsse, Linkkonfiguration, CLI/PBF-Export und Abbruch.

Lokal bestehen 563 gezielte Python-/Integrationstests (darunter 45 neue
Batch-Tests) sowie 49 Rust-Tests, rustfmt und Clippy mit `-D warnings`. Die
gesamte Python-Suite wurde nicht erneut ausgeführt.

Der reproduzierbare Prüfer `scripts/check-native-model-batch.py` vergleicht
geordnete Modell-JSON-Bytes und Flussfehler in der Reihenfolge Stufen / Batch /
Batch / Stufen. Er nutzt eine gemeinsam importierte Region und prüft nach
jedem Lauf die unveränderten Haltezähler. Der Nachweis steht unter
`docs/migration-proofs/niedersachsen-native-model-batch-20261017.json`.
Diese Prüfung ersetzt keine Website-, RAM- oder Deutschland-Abnahme.

Die [Anbindung an den regionalen Publikationsablauf](native-regional-model-batch-site.md)
ist experimentell zuschaltbar. Auch [begrenzte native Parallelität](native-model-parallel.md)
ist inzwischen optional verfügbar. Cache,
Fortsetzung, Gesamtressourcensteuerung und verbleibende CLI-/Netzwerkpfade
bleiben offen.

Die reale Prüfung verwendet die gepinnte Niedersachsen-PBF vom 15. Oktober:
Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste und Leine. Zwischen den
ersten drei und den übrigen Flüssen steht absichtlich `QMISSING`. Alle acht
Modelle sind in vier Durchläufen bytegleich; Fehlerphase und -text für den
fehlenden Fluss stimmen ebenfalls überein. Nach jedem Lauf bleiben Quelle und
Haltezähler erhalten, nach Quellfreigabe sind alle sechs Zustandszähler null.

| Warme Modellrunde auf derselben Region | Dauer |
| --- | ---: |
| Bisherige native Stufenkette, 1 | 40,874 s |
| Serieller Rust-Batch, 1 | 40,889 s |
| Serieller Rust-Batch, 2 | 41,656 s |
| Bisherige native Stufenkette, 2 | 39,976 s |

Keine anderen Builds oder Tests liefen gleichzeitig. Diese Zahlen begründen
keinen Geschwindigkeitsvorteil. Sie enthalten Modellabruf, Hashvergleich und
Freigabe, aber nicht den einmaligen Regionsimport und die Indexvorbereitung.
Das ist keine Gesamtbauzeitmessung. Der Gewinn dieses Schritts ist die native
Modellsteuerung als Grundlage für die nächste Integration und Parallelisierung.
