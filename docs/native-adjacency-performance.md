# Einzelne Nachbarn direkt im Regionalindex speichern

Der Regionalindex speicherte bisher für jeden Knoten eine `Vec<i64>` mit seinen
Wegen sowie für jeden Weg eine solche Liste mit seinen Relationen. Auch genau
ein Nachbar benötigte dadurch eine separate Heap-Allokation. Wiederholte
Auswahlabfragen mussten nach dem HashMap-Zugriff noch diesen Speicher lesen.

Der häufige Einzelwert liegt jetzt direkt im Map-Eintrag. Erst ein zweiter
verschiedener Nachbar erzeugt einen Vektor. Dessen Header wird ebenfalls
ausgelagert, damit der gesamte Wert auf 64-Bit-Systemen 16 statt 24 Bytes
belegt. Mehrfachnachbarn benötigen dafür einen zusätzlichen indirekten Zugriff.
Die Signaturen und Auswahlverfahren bleiben gleich; auch die vollständige
CPython-kompatible Iterationsreihenfolge wird beibehalten.

Die Speicherabrechnung enthält den ausgelagerten Vektorheader und seine
tatsächliche Kapazität. Die bisherige konservative Pauschale von 64 Bytes je
Map-Kapazitätseinheit bleibt bestehen. Die Einsparung im kleineren Map-Eintrag
wird damit nicht zusätzlich als verfügbarer Cache-Speicher angesetzt.

## Lokaler Vergleich

Release-Messung mit Rust 1.99.1, am 8. November 2026. Verglichen werden die
bisherigen, bereits vorsortierten Vec-Nachbarschaften mit der neuen Darstellung.
Es handelt sich ausdrücklich nicht um den älteren Vergleich mit temporären
CPython-Mengen je Knoten.

Der synthetische Index enthält 90 % Einträge mit einem und 10 % mit drei
Nachbarn. Die alte Darstellung wird mit derselben push-Logik wie der bisherige
Index aufgebaut; die erste Vec-Allokation und ihre Kapazität bleiben erhalten.
Beide Maps verwenden denselben Hash-Schlüssel. Die Abfragen prüfen vor jeder
Zeitmessreihe die exakte Ergebnisreihenfolge. Je Abfragebreite werden rund eine
Million Knotenabfragen gemessen; die Laufreihenfolge wechselt zwischen alt/neu
und neu/alt.

| Indexeinträge | Knoten je Abfrage | Messpaare | Median des Zeitquotienten neu/alt |
|---:|---:|---:|---:|
| 1.000.000 | 32 | 7 | 0,9910 |
| 1.000.000 | 4.096 | 7 | 0,9040 |
| 1.000.000 | 65.536 | 7 | 0,9509 |
| 4.000.000 | 32 | 21 | 0,9489 |
| 4.000.000 | 4.096 | 21 | 0,7567 |
| 4.000.000 | 65.536 | 21 | 0,6518 |

Die Messung mit vier Millionen Einträgen umfasst drei getrennte Prozesse mit
jeweils neu initialisierten HashMaps. Dort sinkt die Abfragezeit im Median um
5,1 %, 24,3 % bzw. 34,8 %. Beim kleineren Index ist der Gewinn geringer.

Die konservative Speicherberechnung für die Maps ergibt:

| Einträge | Bisher | Neue Darstellung |
|---:|---:|---:|
| 1.000.000 | 149.440.512 Bytes | 123.040.512 Bytes |
| 4.000.000 | 597.762.048 Bytes | 492.162.048 Bytes |

Das sind jeweils 17,7 % weniger im berechneten Indexbudget. Diese Werte sind
keine RSS-Messungen und enthalten keine Aussage über den gesamten Build.

## Wiederholen

```sh
cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_inline_adjacency -- --ignored --nocapture

FLUSSDIAGRAMME_ADJACENCY_BENCH_NODES=4000000 \
  cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_inline_adjacency -- --ignored --nocapture
```

Der Benchmark ist manuell und von der normalen Testsuite ausgenommen.
Die Regressionstests prüfen Einzelwerte, die Umwandlung zu Mehrfachnachbarn,
Duplikate, Kollisionen, vorzeichenbehaftete Extremwerte, überlappende Abfragen
und die Speicherabrechnung.

## Erwartung für DACH

Die Änderung zielt auf die Nachbarschaftsabfragen innerhalb der Gewässerauswahl
und auf weniger Allokationen beim Aufbau des Regionalindex. Der gemessene
Gewinn dieser Abfragen lässt sich nicht als gleicher prozentualer Gewinn der
gesamten Gewässerauswahl oder des gesamten Builds ansetzen. Ein DACH-Vergleich
mit dieser Binärdatei liegt noch nicht vor; eine konkrete Sekundenersparnis
wird daher nicht behauptet.

Für einen späteren Vergleich muss wegen der bestehenden Binärbindung einmalig
ein Cache aufgebaut werden. Änderungen können vor diesem Lauf gebündelt
werden, um zusätzliche vollständige Neuaufbauten zu vermeiden.
