# Publikationsauswahl und Datensatzexport bündeln

`dataset_publication_file` (Schema 108) sammelt die Hauptpfadknoten aus den
Modellen, berechnet die bisherige konservative Auswahl und exportiert die
ausgewählten Datensätze in eine temporäre NDJSON-Datei. Python erhält eine
kleine Bestätigung mit Quellschlüssel, Pfad, Länge, SHA-256, Datensatz- und
Blockzahlen. Die Auswahl-ID-Listen und die einzelnen Exportanfragen werden
nicht mehr zwischen Worker und Python hin- und hergeschickt.

Auswahlregeln und Datensatzaufbereitung teilen sich die Implementierung mit
Schema 107 und `dataset_records`. Die Reihenfolge bleibt Nodes, Ways,
Relations, jeweils in ursprünglicher Quellenreihenfolge und in Blöcken mit
höchstens 4.096 Datensätzen. Jede Dateizeile enthält Schema, Feld, Offset und
die bisherigen Datensatzobjekte. Native PBF-Tag-Reihenfolge und Python-
Tag-Ausnahmen werden über dieselben Hilfsfunktionen wie zuvor wiederhergestellt.
Die bisherigen Auswahl-/Exportmethoden bleiben für direkte Aufrufer verfügbar.

Python liest die Datei zeilenweise mit dem bisherigen Antwortlimit als
Obergrenze pro Block. Es prüft Bestätigung, Quellschlüssel, Dateipfad,
Feld-/Blockreihenfolge, Offsets, Objekttypen, i64-Identitäten, eindeutige
Datensatzanzahlen sowie vollständige Länge und SHA-256. Erst nach erfolgreicher
Prüfung wird die gesamte lokale Publikationsansicht zurückgegeben. Auch ein
Fehler im zweiten Block gibt keine teilweise gefüllte Ansicht an den Aufrufer.
Die Dateigröße insgesamt darf das Blocklimit überschreiten.

Der Writer legt ausschließlich neue Dateien an und überschreibt keine
existierenden Dateien oder Symlinks. Anfrage-/Auswahlfehler erzeugen keine
Ausgabe. Bei Schreibfehlern wird die begonnene Exportdatei entfernt. Der
Python-Kontext entfernt Übergabedatei und temporäres Verzeichnis bei Erfolg
und bei Fehlern. Fachliche Fehler verändern weder Quelle noch fremde Cachewerte;
Quelle und Session bleiben danach nutzbar. Der bestehende Abbruchvertrag für
defekte äußere Protokollframes bleibt unverändert.

Die temporäre Datei wird einmal geschrieben und einmal gelesen. Diese Daten
werden weiterhin von Rust nach Python übertragen, über das Dateisystem.
Die ausgewählten OSM-Objekte bleiben anschließend als globale Python-Ansicht
erhalten. Es wird kein weiterer gehaltener Auswahlindex angelegt und kein
zusätzliches dauerhaftes Workerbudget reserviert. Der Dateisystemplatz und
Dateicache sind nicht durch das logische Quellenbudget begrenzt.

Worker für Schema 108 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Prüfungen

1.401 verschiedene Python-Fälle (69 neue, 1.332 bestehende) und 64 Rust-Tests
bestehen. Rust-Formatprüfung und Clippy `--all-targets -- -D warnings` sind grün.
Die vollständige Python-Suite wurde nicht ausgeführt.

Die neuen Fälle vergleichen alle Gewässerflächenreferenzen mit dem bisherigen
Selektor/Export, prüfen Quellen- und Tag-Reihenfolge, leere Exporte und
Blockgrenzen von 1 bis 8.193 Nodes. Fehlerhafte Bestätigungen, manipulierte
Dateien mit neu berechnetem Hash, falsche Offsets/Typen/IDs/Zahlen, doppelte
Datensätze, fehlende Zeilenenden und angehängte Daten werden abgewiesen.
Ein später nativer Schreibfehler entfernt bereits begonnene Ausgaben;
ein Fehler im zweiten eingelesenen Block gibt keine Teilansicht zurück.
Bestandsdateien, native Quelle und fremde Cachewerte bleiben erhalten.
Die vorhandenen Pipeline-Fehlerprüfungen wurden auf den neuen Exportaufruf
umgestellt; direkte Schema-107-Prüfungen bleiben bestehen.

## Reale Abnahme: Niedersachsen, acht Flüsse

Das kontrollierte Paar verwendet dieselbe gepinnte PBF-Datei, denselben
Release-Worker und dieselben Ressourcen (Batch 4, zwei Modellworker, ein Job).
Die Kontrolle setzt ausschließlich den bisherigen Schema-107-Auswahl- und
Datensatzexport wieder ein. Der vollständige Nachweis steht in
[migration-proofs/niedersachsen-native-publication-export-20261018.json](migration-proofs/niedersachsen-native-publication-export-20261018.json).

| Messwert | Bisheriger Export | Schema 108 |
| --- | ---: | ---: |
| Publikations-RPCs | 118 | 1 |
| Pipe-Anfragen, Bytes | 5.176.533 | 8.306 |
| Pipe-Antworten, Bytes | 46.223.598 | 357 |
| Pipe-Verkehr insgesamt, Bytes | 51.400.131 | 8.663 |
| Übergabedatei, Bytes | 0 | 41.080.258 |
| Logischer Transfer insgesamt, Bytes | 51.400.131 | 41.088.921 |
| CLI-Laufzeit, Sekunden | 87,396 | 85,740 |
| Publikationsphase, Sekunden | 5,867 | 4,419 |
| Prozessbaum-Spitzen-RSS, Bytes | 4.061.937.664 | 4.002.066.432 |

Der Pipe-Verkehr sinkt um 99,983 Prozent. Einschließlich der Übergabedatei
sinkt der logische Transfer um **20,061 Prozent**. Dabei wird die Datei als
Rust→Python-Nutzlast einmal gezählt; sie wird tatsächlich geschrieben und
gelesen. Physische Datenträger-I/O und Seitencache wurden nicht profiliert.
Laufzeit und RSS stammen aus einem einzelnen kontrollierten Paar und sind
keine allgemeine Leistungszusage.

Alle **608 öffentlichen Dateien** sind zwischen beiden Läufen und gegenüber
dem Nachweis von Schema 107 bytegleich, einschließlich Impressum. Die
geordnete Auswahl bleibt bei 440.817 Nodes, 29.293 Ways und 1.558 Relationen;
der Hash der ausgewählten IDs in Quellreihenfolge stimmt überein. Die
kanonischen Inhalts-Hashes aller **117 Datensatzblöcke** stimmen ebenfalls
überein. Diese Hashes vergleichen die Datensatzinhalte, nicht die verschiedenen
Protokollhüllen. Der Buildbericht bleibt nach Ausblenden der Zeitangabe
`slowest_phase` identisch.

Die Übergabedatei und ihr temporäres Verzeichnis sind nach dem Einlesen
entfernt. Nach dem Schließen stehen Quellen-, Regional- und Flächenindizes
sowie Flächenreservierungen auf null; kein Worker bleibt zurück. Es gab
keine Batchfehler, Stagingreste oder Eingriffe der Speichergrenze.
