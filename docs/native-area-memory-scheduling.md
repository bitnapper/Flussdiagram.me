# Gebietsindex vor dem Modellbau vorbereiten

Die Abnahme von Schema 103 meldete mehr Prozessbaum-RSS. Eine erneute Messung
ordnet die Spitze jetzt einem konkreten Vorgang und seinen Prozessen zu:
Während `area_index_pbf` belegen Python 0,735 GiB, der Rust-Worker 2,609 GiB
und `osmium` 2,159 GiB gleichzeitig. Die Summe beträgt **5,503 GiB**.
Außerhalb dieses Imports erreicht der gemessene Prozessbaum höchstens
3,746 GiB. Die öffentlichen 608 Dateien bleiben bytegleich.

Das separate Grenzfiltern startet bisher erst nach dem Modellbau. Zu diesem
Zeitpunkt hat der langlebige Rust-Prozess noch hohen residenten Speicher.
Die zusätzliche `osmium`-Spitze überlagert diesen Bestand. Die Zuordnung
belegt diese Überlagerung; sie unterscheidet nicht alle aktiven Allokationen
von durch den Allocator weiter resident gehaltenen Seiten.

Der native Regionaltreiber erstellt den Schema-103-Index jetzt vor dem
Regionalimport und dem Modellbau. Derselbe Index bleibt bis zur abschließenden
Gebietszuordnung erhalten und wird dort wiederverwendet. Sein Besitzer ist der
äußere `ExitStack`: Er schließt den Index auch dann, wenn bereits Regionalimport,
Katalog oder Flussbau scheitern. Nach erfolgreicher Gebietsanreicherung wird
er wie zuvor explizit geschlossen; das spätere Schließen ist idempotent.

Die vorhandene konservative Gebietsreservierung wird dadurch früher gebucht
und bleibt während Region und Modellen wirksam. Parallele Modell-Lanes erhalten
nur den nach Abzug dieses Index verfügbaren Anteil. Kleine Cachebudgets können
deshalb früher oder bei einem zuvor passenden Modell scheitern; der Treiber
umgeht die Budgetprüfung nicht. Der eigentliche PBF-Import bleibt temporärer
Arbeitsspeicher, keine harte RSS-Grenze. Es gibt keinen neuen Worker oder
zusätzlichen PBF-Durchlauf, keine neue Schema-/Rust-Änderung und keine
plattformabhängigen Eingriffe in den Allocator.

`native_area_preparation_seconds` weist die Vorbereitung gesondert aus und
kann als langsamste Phase erscheinen. Die Gesamtzeit beginnt vor dieser Stufe.
`areas_seconds` misst anschließend nur die bisherige Dateianreicherung und
Abfragen. Einzelne Phasen sind deshalb nicht direkt mit dem alten Ablauf
vergleichbar. Explizite Python-/Compare-Gebiete und Dataset-Gebiete behalten
ihren bisherigen Ablauf.

Die Messung ordnet jede Probe über monotone Operationszeitstempel zu. Sie
summiert den RSS von CLI und Nachfahren im Abstand von mindestens 50 ms und
bewahrt die Prozesse der jeweiligen Phasenspitze. Geteilte Speicherseiten können
mehrfach gezählt werden. Das erklärt Prozessbaum-RSS, keine exakten Heapgrößen.

## Kontrollierte Abnahme

Zwei frische Acht-Fluss-Builds verwenden dieselbe gepinnte Niedersachsen-PBF
(508.022.013 Byte, SHA-256
`36e4dd51aecbcae3df419343d818cab1c9e924fa57a59fff65fa83130abc6fa2`),
dasselbe Release-Binary, Batchgröße vier, zwei Modellworker und einen Buildjob.
Die Referenz ist der gemergte Stand von #477; der neue Lauf ändert ausschließlich
die Python-Steuerung und ihren Vorbereitungszeitpunkt. Während beider Messungen
laufen keine Tests oder Compiler.

| Messgröße | Später Indexaufbau | Vorgezogener Indexaufbau |
| --- | ---: | ---: |
| Prozessbaum-Spitze | 5,503 GiB | 3,779 GiB |
| Spitze während Grenzimport | 5,503 GiB | 2,331 GiB |
| CLI-Wallzeit | 135,566 s | 135,776 s |
| Öffentliche Dateien | 608 | 608 |
| Modellworker gleichzeitig | 2 | 2 |
| Logisches Cachebudget | 6.144 MiB | 6.144 MiB |

Die abgetastete Prozessbaum-Spitze sinkt in diesem Messpaar um
**31,337 Prozent**. Der frühe Grenzimport erreicht
nur noch 2,331 GiB: Python benötigt dort
0,060 GiB, Rust
0,109 GiB und osmium
2,162 GiB.
Die globale neue Spitze liegt später bei den Veröffentlichungsdatensätzen,
ohne gleichzeitig laufendes osmium. Die Laufzeiten sind praktisch gleich;
aus diesem einen Paar wird keine allgemeine Beschleunigung abgeleitet.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen und gegenüber
der Schema-103-Abnahme bytegleich. Die Buildberichte sind nach Entfernung
ausschließlich von `slowest_phase` gleich. Beide Läufe bauen acht Flüsse neu,
ohne Cachetreffer, Batchfehler, Stagingreste oder Eingriff des 7-GiB-Wächters.
Der Index wird jeweils genau einmal erstellt; alle 757 Queries bleiben erhalten.
Im neuen Lauf endet seine Erstellung vor dem Regionalimport und beiden
Modellbatches. Die Modelle nutzen weiterhin maximal zwei Worker, insgesamt
vier Modellthreadstarts. Nach beiden Builds bleibt kein Worker übrig.

**921 verschiedene Python-Fälle** bestehen. Sechs neue Prüfungen sichern die
Reihenfolge, wiederverwendeten Index, Reservierung bei parallelen Modellen,
bytegleiche vollständige Artefakte, vorbereitungsbezogene Metriken und Freigabe
bei Fehlern in Regionalimport, Katalog und Gebietsdateiveröffentlichung.
Ein abgelehnter Gebietsindex startet keine Region; fremde Schlüssel bleiben
erhalten. Python-Compilecheck und `git diff --check` bestehen. Rust und Binary
sind unverändert; die vollständige Python-Suite wurde nicht ausgeführt.

Der [maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-area-memory-scheduling-20261018.json)
enthält beide vollständigen RSS-/Operationstraces in verlustfrei geprüfter
Spaltendarstellung, Prozess- und Phasenspitzen, Befehle, Messskripte,
PBF-/Binary-/Quell-/Artefakthashes und Testlogs. Die Spalten und Wertelisten
sind im JSON benannt; Zeitstempel verwenden die gemeinsame monotone Uhr.

Als nächstes bleibt das Bündeln der noch einzeln von Python gesteuerten
Gebietsabfragen und der anschließenden Dateianreicherung offen.
