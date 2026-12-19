# Wiederverwendbare native Flussworker

Historischer Stand des Python-Regionalbuilds. Der experimentelle Schalter wurde
entfernt. Die folgenden Befehle und Messungen beziehen sich auf den damaligen
Stand. Für reguläre Builds gilt der [native Regionalbuild](native-operational-build.md).

`--native-worker-reuse` aktiviert experimentell einen privaten Rust-Worker pro
Python-Poolprozess über mehrere Flussjobs. Die Option ist standardmäßig aus:
Die bisherigen Messungen belegen keinen allgemeinen Zeit-/Speichervorteil.
Ohne den Schalter bleibt es bei einem eigenen Rust-Prozess je neu berechnetem
Fluss. Bei `--jobs 1` gilt der bisherige serielle Pfad.

## Lebensdauer und Fehler

Der Pool verwendet weiterhin `spawn`. Sein Initialisierer bekommt nur die
Programmargumente und das Speicherbudget. Die Session startet beim ersten
Job; vollständig aus dem Rendercache bediente Builds starten keine privaten
Flussworker. Die regionale Quelle bleibt getrennt. Jeder Fluss importiert
seine frische native Teilmengendatei unter dem Handle `river`.

Nach Erfolg werden das Flussdataset und die temporären Modellhandles
freigegeben. Vor Wiederverwendung müssen alle sechs gehaltenen Objekt-/
Bytezähler null sein. Import-/Modell-/Renderfehler, Timeout, Prozessabbruch,
fehlerhafte Freigabe oder verbliebener Zustand beenden die Session. Der nächste
Job startet einen neuen Rust-Prozess. Der fehlgeschlagene Job wird nicht
wiederholt, seine ursprüngliche Fehlermeldung bleibt erhalten.

Ein Prozessfinalisierer schließt die Session beim regulären Pool-Ende. Echte
Prozesstests prüfen gleiche PIDs bei erfolgreichen Jobs, den PID-Wechsel nach
einem Fehler und nicht mehr vorhandene Rust-PIDs nach dem Pool-Ende. Serielle
Builds, direkte Einzelaufrufe und fremde Sessions behalten ihre bisherigen
Besitzer und Lebensdauern.

Leere gehaltene Zähler begrenzen den RSS nicht. Der native Allocator kann
freigegebene Seiten behalten. `--native-cache-mib` bleibt ein geschätztes
Datenbudget pro Worker, keine Gesamt-RAM-Grenze.

## Aufruf und Fehlerfeedback

```sh
flussdiagramme-regional-build \
  --pbf-input niedersachsen.osm.pbf --output dist-native \
  --model-backend native --regional-backend native \
  --structural-qa-backend rust --jobs 2 --native-cache-mib 6144 \
  --native-worker-reuse \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --layout-preset metro --fail-on-render-error
```

Die Python-API bietet `native_worker_reuse=True`. CLI und Benchmarkskript
verlangen dafür den nativen Regionalmodus. Der Worker aus #449 kann
weiterverwendet werden; es gibt keine geänderten Rust-Quellen oder Protokolle.

Die Poolrichtlinie steht als `native_worker_reuse` in `build-metrics.json` und
`build-metrics-details.json.gz`. Zurückgelieferte parallele Flussjobs enthalten
bei aktivierter Option zusätzlich `native_worker`:

| Feld | Bedeutung |
| --- | --- |
| `process_pid`, `worker_pid` | Python-Poolprozess und Rust-Worker |
| `generation` | Worker-Neustartzähler innerhalb dieses Poolprozesses |
| `job_in_generation` | Jobnummer innerhalb dieses Rust-Prozesses |
| `reused` | Der Rust-Prozess hatte bereits einen vorherigen Job |
| `reusable_after_job` | Nach diesem Job für weitere Flüsse verfügbar |
| `retained_after_job` | Sechs leere Zustandszähler nach Erfolg, sonst null |

Frühe Start-/Import-/Freigabefehler können ohne diesen Eintrag zurückkommen.
Die Information wird nicht in fachliche Buildberichte oder Flussdateien
übernommen. `native_worker.reused` bezeichnet Prozesswiederverwendung; das
bisherige `reused` am Flussergebnis bezeichnet weiterhin einen Rendercache-Treffer.
PIDs und Jobzähler liegen außerhalb der aufsummierten Zeitfelder.

Die gepoolte Jobzeit umfasst Start und Freigabe. Die Einzelphase
`native_subset_import_seconds` misst weiterhin nur den Import. Für
Versionsvergleiche ist die gesamte CLI-Zeit maßgeblich. Für Fehlerfeedback
Buildbericht und Metrikdetails sowie Aufruf und Version weitergeben.

## Prüfung und Messung

Nach Wiederherstellung der Arbeitsumgebung bestehen 518 gezielte Python- und
Integrationstests erneut. Dazu gehören echte Wiederverwendung, ein fehlerhafter
Fluss zwischen erfolgreichen Jobs, Neustart und Finalisierung, Timeout,
Abbruch, Zustandreste, Freigabefehler, Besitz-/Konfigurationsprüfungen,
CLI-/Benchmarkweitergabe, Cache und serielle/parallele Artefaktvergleiche.
Die gesamte Python-Suite und Rust-Tests wurden nicht erneut ausgeführt.

Vier frische Builds je Arbeitslast in Reihenfolge vorher/nachher/nachher/vorher,
jeweils mit zwei Jobs, ohne Rendercache oder parallele andere Builds/Tests.
Referenz ist main nach #450, nachher ist derselbe Stand mit aktivierter Option.

| Arbeitslast | CLI vorher, Lauf 1 / 2 | CLI mit Wiederverwendung, Lauf 1 / 2 | Mittlere CLI-Zeit vorher → nachher |
| --- | ---: | ---: | ---: |
| Niedersachsen: drei ausgewählte Diagramme | 61,637 / 62,363 s | 60,101 / 62,561 s | 62,000 → 61,331 s |
| 40 synthetische Fixture-Flüsse | 1,967 / 1,912 s | 1,822 / 1,824 s | 1,940 → 1,823 s |

Im echten Drei-Flüsse-Build beträgt der mittlere Zeitunterschied rund 1,1 %,
kleiner als die Streuung der neuen Läufe. Der mittlere Prozessbaum-Peak-RSS
steigt von rund 4,23 auf 4,31 GiB (etwa 1,9 %). Ein belastbarer Gesamtvorteil
ist damit nicht nachgewiesen. Im sehr kleinen synthetischen Batch beträgt
der Zeitgewinn rund 6,0 %; der abgetastete Peak sinkt von rund 248 auf 235 MiB.
Das ist kein Nachweis für große reale Regionen.

Die Option verwendet bei 40 Jobs zwei beobachtete private Rust-PIDs; 38 Jobs
verwenden einen bereits benutzten Worker. Alle überprüften gehaltenen Zustände
sind nach Erfolg leer. In den realen Läufen wird einer von drei Jobs mit
derselben Rust-PID wie sein Vorgänger ausgeführt. Alle acht Builds bleiben
ohne Renderfehler, Wiederverwendung aus dem Rendercache oder Speicherschutzabbruch.
Alle 475 realen beziehungsweise 455 synthetischen veröffentlichten Dateien
sind zwischen den jeweiligen vier Läufen bytegleich; fachliche Berichtsfelder
stimmen ebenfalls überein. Zeit-/Buildberichte und Cachezustände werden separat
behandelt. Es bleiben keine temporären Artefaktverzeichnisse in diesen Ausgaben.

Vor dem Reset der transienten Umgebung hatten frühere Probeläufe sogar längere
Zeiten gezeigt. Ihre Rohdateien sind verloren; die im Chat festgehaltenen Werte
stehen im Nachweis nur als ausdrücklich gekennzeichnete Sitzungsnotiz und sind
keine Abschlussmessung. Die neuen Läufe und 518 Tests wurden nach Wiederherstellung
erneut ausgeführt. Python-/Bibliotheksversionen und Hashes sind im Nachweis erfasst.
Wegen der kleinen Stichprobe, früheren Gegenbeobachtung und des höheren realen
Speicherpeaks bleibt Wiederverwendung eine explizite experimentelle Option.

Rohdaten und Grenzen:
[Nachweis](migration-proofs/niedersachsen-native-worker-reuse-20261017.json).
