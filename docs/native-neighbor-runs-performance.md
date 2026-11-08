# Wiederholte Einzelwege bei Nachbarschaftsabfragen

Bei der Nachbarschaftsabfrage liefern mehrere Knoten häufig denselben
einzelnen Weg. Bisher wurde dieser Weg für jeden Knoten erneut in die
Ergebnismenge eingefügt. Das ist semantisch wirkungslos, benötigt aber
jeweils die Hash- und Tabellensuche der Ergebnismenge.

Die Abfrage merkt sich jetzt den zuletzt gelieferten Einzelweg und
überspringt dessen erneutes Einfügen bei einer Fortsetzung derselben Serie.
Mehrfachnachbarn werden weiterhin vollständig in ihrer vorhandenen
Reihenfolge zusammengeführt und beenden die Einzelwegserie. Fehlende
Nachbarn liefern keine ID.

Ein Doppeleintrag ändert in IdSet::insert weder Tabellenbelegung noch
Füllstand oder Größe. Das Auslassen dieser Einfügungen bewahrt daher auch
die spätere Iterations- und Kopierreihenfolge. Die Nachbar-Map wird weiterhin
für jeden Knoten abgefragt. Gespart wird die zusätzliche Suche in der
Ergebnismenge; es entsteht kein dauerhafter Cache.

## Validierung

Die Regressionstests vergleichen mit der bisherigen Abfrage die enthaltenen
IDs, ihre exakte Reihenfolge, die Kapazität sowie nachfolgende Vereinigungen.
Sie variieren Serienlängen, fehlende Nachbarn, Mehrfachnachbarn, einzelne
und kollidierende IDs sowie vorzeichenbehaftete Extremwerte.
Die vollständige Release-Suite besteht mit 145 erfolgreichen Tests;
sechs manuelle Benchmarks sind von diesem Lauf ausgenommen.

## Lokaler Vergleich

Release-Messung mit Rust 1.99.1 am 8. November 2026. Der synthetische Index
enthält eine Million dicht aufeinanderfolgender Knoten-IDs. Abgefragt wird
jeweils der Bereich ab null mit 32, 4.096 oder 65.536 Knoten.

Fünf Nachbarschaftsmuster bilden unterschiedliche Wiederholungen ab:

- Serien: Je 16 Knoten teilen sich einen einzelnen Weg.
- Gemischt: Wie Serien; jeder zehnte Knoten liefert zusätzlich einen zweiten Weg.
- Eindeutig: Jeder Knoten liefert einen anderen Einzelweg.
- Wechselnd: Die Einzelwege wechseln zwischen zwei IDs; keine direkte Wiederholung.
- Mehrfach: Jeder Knoten liefert zwei Wege; der Einzelweg-Merker wird nicht genutzt.

Jeder Messblock verarbeitet über wiederholte Abfragen etwa eine Million
Knoten. Die Reihenfolge alt/neu und neu/alt wechselt. Drei Prozesse mit
je sieben Paaren ergeben 21 Messpaare pro Fall. Die Tabelle zeigt den
Median der gepaarten Zeitquotienten neu/alt:

| Abgefragte Knoten | Serien | Gemischt | Eindeutig | Wechselnd | Mehrfach |
|---:|---:|---:|---:|---:|---:|
| 32 | 0,7854 | 0,8477 | 0,9669 | 0,9677 | 0,9735 |
| 4.096 | 0,8297 | 0,7032 | 0,9888 | 0,9677 | 1,0120 |
| 65.536 | 0,8568 | 0,6235 | 0,9500 | 0,9455 | 0,8711 |

Bei den Serien sinkt die Abfragezeit damit um 14,3–21,5 %, bei der gemischten
Nachbarschaft um 15,2–37,6 %. Die Kontrollfälle ohne überspringbare Serie
reichen von 1,2 % längerer bis 12,9 % kürzerer Laufzeit. Einzelne Messpaare
streuen. Die direkte Behandlung der beiden Nachbarschaftstypen kann auch
diese Kontrollfälle beeinflussen.

```sh
cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_neighbor_runs -- --ignored --nocapture
```

## Erwartung für DACH

Dies ist ein Vergleich der Nachbarschaftsabfrage. Die tatsächliche
Serienhäufigkeit in der Auswahlreihenfolge von DACH ist nicht separat
gemessen. Die dichten synthetischen Knoten-IDs repräsentieren keine
vollständige DACH-Auswahl. Eine Sekundenersparnis für die gesamte
Gewässerauswahl oder den Build wird deshalb nicht aus der Tabelle abgeleitet.

Die Änderung ergänzt die Kontaktprüfung aus PR #608. Die bestehende
Binärbindung invalidiert nach dem Neubau weiterhin einmalig alte Caches;
ein späterer DACH-Vergleich kann beide Änderungen gemeinsam messen.
