# Weniger temporäre Kopien im Seitennetz- und Astaufbau

Der Wiederholungstest nach #546 verarbeitet drei reale Subsets dreimal im
selben Prozess. Alle Modell-Hashes stimmen überein, alle Store-Bestände sind
nach Freigabe leer, Swap bleibt null. Das Prozessmaximum erreicht bereits in
Runde 1 rund 3,75 GiB und steigt danach nicht weiter. Der RSS nach jeder ganzen
Runde liegt bei 3144, 3055 und 3144 MiB. Das spricht für Wiederverwendung,
beweist aber keine Leak-Freiheit des gesamten regionalen Builds.

Diese Änderung reduziert zusätzliche Kopien innerhalb der beiden Modellphasen:

- Seitennetz-Graphanfragen übernehmen fertige Way-/Kanten-JSON-Arrays direkt.
  Die vorbereitete Kantenliste wird konsumiert; der temporäre Graph-Response
  wird vor Orientierung und Pfadsuche freigegeben.
- Gruppierte Pfadkandidaten referenzieren die vorhandenen Kandidaten. Ihre
  Reihenfolge und die Auswahlindizes bleiben erhalten.
- Der wiederverwendete Metadatenkontext übernimmt seine Eingabearrays einmalig.
  Der Referenzpfad ohne Wiederverwendung behält seine benötigten Eingaben.
  Metadaten-Pfadanfragen übernehmen das jeweils fertige Array.
- Die Astfilterung leiht vorhandene Seitennetz-/Transferäste aus und kopiert nur
  die tatsächlich ausgewählten Äste einmal in das neue Ergebnis. Zuvor wurden
  erst alle Äste und dann die ausgewählten Äste nochmals kopiert.
- Filter- und Direktastanfragen übernehmen ihre JSON-Arrays. Direkte Äste und
  Untergrund-Ergebnisse werden aus ihren temporären Antworten verschoben.

Hydrologische Auswahl, Reihenfolge, Entfernungen, Konfiguration und öffentliche
Schemas bleiben unverändert. Keine Allocator-, Threadpool- oder Budgetänderung.
Die Höhe einer realen RSS-/Laufzeitersparnis ist erst mit Messung belegt.

## Vergleich mit vorhandenen Subsets

```sh
cargo build --release --locked \
  --manifest-path rust/catalogue-geometry/Cargo.toml && \
PYTHONPATH=src python scripts/diagnose-side-routes.py profile \
  --previous side-route-ab/comparison.json \
  --worker rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --allow-worker-change \
  --native-cache-mib 18830 \
  --output-dir side-route-branch-memory
```

Der neue Ausgabeordner muss noch nicht existieren. Benötigt werden ausschließlich
die vorhandene A/B-Referenz und deren drei Subset-Dateien; kein voller DACH-Lauf.
`side-route-branch-memory/phases.json` lässt sich mit dem isolierten Profil nach
#545 vergleichen. Die vollständigen Prefix-/Seitennetz-/Endmodell-Hashes werden
automatisch gegen die ursprüngliche Referenz geprüft. Isolierte Profile enthalten
keine regionalen Indizes und keinen produktiven Threadpool; Diagnose-Hashes
erzeugen selbst temporäre Modellkopien. Kein Rückschluss auf den gesamten
DACH-RSS allein aus diesem Test.

## Lokale Validierung

111 Rust-Tests und 414 Python-Tests bestanden, ohne übersprungene Tests.
Die Python-Auswahl umfasst Seitennetze, Äste, Metadaten-/Routen-/Untergrund-
Wiederverwendung, vollständige Modelle und wiederholte Lebenszyklen im selben
Rust-Prozess. Getestet wurde das neu gebaute Debug-Binary; ein Release-Profil
mit den großen realen Subsets steht noch aus.
