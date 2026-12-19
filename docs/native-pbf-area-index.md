# Gebietsindex direkt aus PBF

Fortsetzung: Die hier gemessene Speicherüberlagerung wird durch
[vorgezogenen Indexaufbau](native-area-memory-scheduling.md) behoben. Die
folgenden Zahlen dokumentieren den vorherigen Ablauf von #477.

Der native Regional-CLI lädt die Grenzgeometrie jetzt im Worker. Bei
`--regional-backend native --model-backend native` und automatischer oder
expliziter Rust-Gebietszuordnung entfällt der Python-Grenzdatensatz vollständig.
`area_index_pbf` (Schema 103) überträgt nur PBF-Pfade, osmium-Kommando und die
exakte GEOS-Laufzeit. Schema 102 fragt die gehaltenen Polygone anschließend ab.

Rust verwendet denselben separaten osmium-Filter
`wr/boundary=administrative,national_park,protected_area`. Der bestehende native
PBF-Importer erhält Objekt- und Dateireihenfolge sowie die Regeln für
überlappende Extrakte. Er bewegt die normalisierten Datensätze direkt in die
Polygonkonstruktion, ohne den vollständigen Geometriedatensatz als JSON-Value
oder IPC-Paket aufzubauen. Nach dem Aufbau werden die Rohdaten freigegeben.
Der bestehende GEOS-Kontextthread, die Polygonregeln und die Query-Implementierung
werden wiederverwendet.

Python erhält nur das kompakte Gebietsmanifest. Es prüft dessen Felder, Typen,
Kategorien und eindeutige Identitäten; weitere Antworten werden gegen dieses
unveränderliche Manifest geprüft. Das ist keine unabhängige Python-Prüfung der
PBF-Quelldaten. Dafür bleibt `--areas-backend compare` verfügbar: Es lädt die
Python-Grenzdaten und verwendet weiterhin den Schema-101-Vergleichspfad.
Auch `--areas-backend python`, direkte Dataset-Aufrufer und freie Schema-44-
Aufrufe behalten ihre bisherigen Pfade. Öffentliche Feldreihenfolge und
veränderbare Metadatenobjekte bleiben erhalten.

Die Reservierung bleibt **2 MiB plus 16-fache serialisierte Quellgröße**.
Der Worker zählt die Serialisierung der typisierten Eingabe ohne JSON-Puffer.
Er prüft die Mindestreservierung vor dem Import und die vollständige Schätzung
vor GEOS-Aufbau/Threadstart. Wie beim nativen Datensatzimport ist der temporäre
PBF-Import nicht durch eine harte RSS-Grenze begrenzt. Import-/GEOS-Fehler
veröffentlichen weder Handle noch Buchung. Drop wartet auf die Freigabe von
Polygonen, Kontext und Thread. Native Regionaldaten werden vorher freigegeben.

Neu bauen und wie bisher starten:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
flussdiagramme-regional-build --pbf-input region.osm.pbf --output output \
  --regional-backend native --model-backend native --structural-qa-backend rust \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --native-cache-mib 6144 --native-model-batch-size 4 --native-model-workers 2 --jobs 1
```

Die Koordinatenbildung, einzelne Gebietsabfragen, Dateianreicherung und globale
Nachbereitung werden weiterhin durch Python orchestriert. Der Index verwendet
weiter die bisherigen Bounding-Box-Prüfungen, keinen neuen STRtree.

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds derselben gepinnten Niedersachsen-PBF (508.022.013 Byte,
SHA-256 `36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`)
verarbeiten Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste und Leine.
Die Referenz verwendet den gemergten Python-Stand von #476 mit Schema 101;
der neue Pfad verwendet Schema 103. Beide verwenden dasselbe neue Release-Binary,
Rust-Gebiete, Batchgröße vier, zwei Modellworker, einen Buildjob und 6.144 MiB
logisches Workerbudget. Während der Messung laufen keine Tests oder Compiler.

| Vollständiger Regionalbuild | Python-PBF-Quelle / Schema 101 | Native PBF-Quelle / Schema 103 |
| --- | ---: | ---: |
| Vollständige Geometriepakete aus Python | 1 | 0 |
| Erstellungsframe | 80.831.999 Byte | 435 Byte |
| Gebiets-RPCs einschließlich Drop | 759 | 759 |
| Gebiets-Anfrageframes | 81.447.536 Byte | 615.972 Byte |
| Gebiets-Antwortframes | 582.069 Byte | 582.069 Byte |
| Gebietsverkehr beider Richtungen | 82.029.605 Byte | 1.198.041 Byte |
| CLI-Wallzeit | 141,423 s | 147,639 s |
| PBF-Ladephase in Python | 20,841 s | 0,000 s |
| Gebietsstufe | 9,856 s | 25,163 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,339 GiB | 5,590 GiB |
| Öffentliche Dateien | 608 | 608 |

Der Gebietsverkehr einschließlich Erstellung, aller 757 Queries, Drop, Hüllen
und Zeilenenden sinkt in diesem vollständigen Acht-Fluss-Build um
**98,540 Prozent**. Andere Workeraufrufe wie
Modell-, SVG-, GeoJSON- und Dateiansichtstransfers sind ausgeschlossen; dies ist
keine Prozentangabe für den gesamten IPC des Builds. Die Anzahl der RPCs bleibt
gleich. Die Erstellungsanfrage enthält nur noch Steuerdaten und PBF-Pfade.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen und gegenüber
der vorherigen Schema-101/102-Abnahme bytegleich. Alle **758** Deskriptoren
(Indexaufbau plus acht Hauptpfad- und 749 Zweigpunktabfragen) stimmen in
Reihenfolge, Flusskennung, Modus und Koordinatenzahl überein. Die Buildberichte
sind nach Entfernung ausschließlich von `slowest_phase` gleich; beide Läufe
melden tatsächlich dasselbe Rust-Gebietsbackend. Es gibt acht neue Builds,
keine Cachetreffer, Batchfehler, Stagingreste oder Eingriffe des 7-GiB-Wächters.

Die PBF-Grenzladung wandert aus der CLI-Ladephase in die Gebietsstufe. Deren
Einzelzeiten sind deshalb nicht direkt vergleichbar. CLI-Zeit und RSS sind
Werte dieses einen Messpaars; daraus folgt keine allgemeine Laufzeitgarantie.
Der RSS-Sampler summiert alle beobachteten Nachfahren im Abstand von 50 ms;
geteilte Speicherseiten können mehrfach gezählt werden. Die Instrumentierung
hält keinen vollständigen Grenzquellsnapshot zurück.

Je ein nativer Worker, vier Modellthreadstarts und maximal zwei Modellworker
sind beobachtet. Der zusätzliche GEOS-Kontextthread entsteht erst nach dem
Freigeben der Region. Nach Drop sind Gebietsindex, gebuchte Gebietsbytes und
Kontextthread jeweils null. Nach dem Build bleibt kein Worker übrig.

Validierung: **915 verschiedene Python-Prüffälle** (426 bestehende gezielte,
40 neue Schema-103-Fälle und 449 weitere), **64 Rust-Tests**, Formatprüfung und
Clippy `--all-targets -- -D warnings` bestanden. Die neuen Fälle prüfen
Polygonregeln, Löcher, Randpunkte, fehlende Geometrie, überlappende Extrakte in
beiden Reihenfolgen, Snapshot nach Entfernen der PBF, Budgets, Importfehler,
verfälschte Manifeste, Schlüsselbesitz, Threadfreigabe und vollständige
Regionalbuild-Parität. CLI-Tests sichern den ausgelassenen Python-Import sowie
die expliziten Python-/Compare-Pfade. Die vollständige Python-Suite wurde
nicht ausgeführt. Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-pbf-area-index-20261018.json)
enthält Quell-, Binary- und PBF-Hashes, Skripte, gemessene Frames, Query-Deskriptoren,
Close-Prüfungen, Testlogs und alle öffentlichen Artefakthashes.

Die gemessene Gesamtzeit steigt von 141,423 auf 147,639 s, der Prozessbaum-Peak
von 4,339 auf 5,590 GiB. Der Peak des Python-Elternprozesses sinkt dagegen von 1.552,54
auf 916,87 MiB. Die Summe aus bisheriger
Python-PBF-Ladung und Gebietsstufe beträgt 30,697 s; die neue Gebietsstufe
inklusive Import benötigt 25,163 s. Auch die unveränderte Flussphase schwankt
von 72,720 auf 84,854 s. Die Gesamtlaufzeit wird deshalb nicht allein dem
Grenzimport zugeschrieben. Die aktuelle Abtastung lokalisiert den höheren
Prozessbaum-Peak nicht nach Phasen; seine Ursache ist offen. Ein Zeit- oder
Speichervorteil ist mit dieser Abnahme nicht nachgewiesen.

Als nächstes muss die höhere Speicherspitze nach Phasen und Prozessen
eingegrenzt werden. Die weiterhin einzelnen Python-gesteuerten Gebietsabfragen
können anschließend pro Fluss gebündelt werden.
