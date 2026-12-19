# Wiederholte Modellzyklen in einem Rust-Prozess

Nach #545 sinkt die gemessene `features`-RSS-Spitze der drei untersuchten
Subsets um rund 29–36 %. Nach Freigabe meldet der Store keine gehaltenen
Objekte mehr, während bei zwei Fällen rund 2,8 GiB RSS bestehen bleiben.
Das allein unterscheidet Allocator-Retention nicht von anderen lebenden
Allokationen. Dieser Test prüft die Wiederverwendung über mehrere Zyklen.

Im Repository mit dem bereits für #545 gebauten Release-Worker ausführen:

```sh
PYTHONPATH=src python scripts/diagnose-side-routes.py profile \
  --previous side-route-ab/comparison.json \
  --worker rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --allow-worker-change \
  --native-cache-mib 18830 \
  --repeat-in-worker 3 \
  --output-dir side-route-persistent-memory
```

Kein PBF-Import und kein vollständiger DACH-Build. Die bestehenden Subset-Dateien
neben `comparison.json` werden verwendet. Der Ausgabeordner muss neu sein.
Die Änderung betrifft nur den Python-Diagnosehelfer; ein erneuter Rust-Build
ist bei vorhandenem #545-Binary nicht erforderlich. `--allow-worker-change`
erlaubt dessen Vergleich mit dem älteren A/B-Binary, nicht abweichende Modelle.

Alle ausgewählten Subsets laufen in jeder Runde in derselben Reihenfolge,
sequenziell im selben Prozess. Die Runde steht in `runs[].round`, die PID in
`worker_pid`. Nach jedem Fluss werden Modell und Datensatz explizit freigegeben.
Alle erfassten Store-Zähler und Byte-Schätzungen müssen null sein. Jeder Lauf
prüft Prefix-, Seitennetz- und Endmodell-Hashes gegen sämtliche zugehörigen
A/B-Referenzläufe. Ausschließlich `dataset_snapshot.revision` wird beim Hashen
auf 1 vereinheitlicht: Der prozesslokale Importzähler steigt bei Wiederholungen,
während die frischen A/B-Worker jeweils Revision 1 haben. Die gelesene Revision
muss eine positive Ganzzahl sein. Kein anderes Feld wird entfernt oder verändert;
das gehaltene Rust-Modell bleibt unverändert. Diese Normalisierung ist im Bericht
explizit ausgewiesen. Binary und Subsets werden vor und nach jedem Lauf geprüft.
Bei Abweichungen wird abgebrochen, der Worker geschlossen und ein unvollständiger
Bericht mit Fehler und bereits erfassten Phasen geschrieben. Ohne die neue
Option bleibt ein frischer Worker je Fluss der Standard.

Die kompakte Ergebnisdatei ist `side-route-persistent-memory/phases.json`.
Vergleiche insbesondere `release_dataset.memory.after.VmRSS_mib` zwischen
denselben Positionen aufeinanderfolgender Runden; außerdem die RSS-Spitzen der
einzelnen Phasen, Swap und Zeiten. `VmHWM` ist ein kumulatives Prozessmaximum,
kein aktueller Speicherbedarf. RSS wird alle 20 ms abgetastet.

Ein Plateau spricht für Wiederverwendung, beweist aber keine Leak-Freiheit.
Wachstum über nur drei Runden beweist umgekehrt keinen Leak. Die Diagnose-Hashes
materialisieren zusätzliche Modellkopien. Region-/Gebietsindex und der Threadpool
des produktiven Builds fehlen. Deshalb ist dies keine Messung des gesamten
DACH-Speicherbedarfs und rechtfertigt allein keine Änderung von Allocator,
Workeranzahl oder Speicherbudget. Es findet kein erzwungenes Heap-Trimmen statt.
