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
