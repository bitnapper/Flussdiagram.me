# Kontakt zum Hauptlauf in einem Durchlauf prüfen

Für ausgewählte Nebenwege prüft die regionale Auswahl zwei Eigenschaften:
Berührt mindestens ein Knoten den Hauptlauf, und enthält der Weg eine
gerichtete Kante von einem Hauptlaufknoten zu einem Knoten außerhalb?

Bisher beantworteten zwei getrennte Durchläufe diese Fragen. Der neue Ablauf
merkt sich die Zugehörigkeit des vorigen Knotens und prüft jeden besuchten
Knoten genau einmal. Beim ersten Übergang von innen nach außen stehen beide
Antworten fest; die Prüfung endet sofort. Bei einem vollständigen Durchlauf
mit N > 0 Knoten sinkt die Zahl der Mitgliedschaftstests von 2N−1 auf N.

Die Wegreihenfolge und die Einfügereihenfolge in die Mengen berührender und
ausgehender Wege bleiben gleich. Die vorgeschaltete Filterung der Wegtypen
bleibt erhalten. Die Prüfung benötigt nur zwei boolesche Zustände und legt
keine zusätzlichen Mengen oder dauerhaften Caches an.

## Validierung

Der Regressionstest vergleicht alle 8.191 binären Kontaktmuster für null bis
zwölf Knoten mit den bisherigen beiden Durchläufen. Weitere Fälle prüfen
Richtung, Duplikate, einzelne Knoten und vorzeichenbehaftete Extrem-IDs.
Die resultierenden Wegmengen werden auf exakte Reihenfolge und Kapazität
verglichen. Die vollständige Release-Suite besteht mit 145 erfolgreichen
Tests; sechs manuelle Benchmarks sind von diesem Lauf ausgenommen.

## Lokaler Vergleich

Release-Messung mit Rust 1.99.1 am 8. November 2026. Der Benchmark verwendet
die tatsächlich eingesetzte Kontaktfunktion und die bisherigen zwei Prüfungen
als Referenz. Die Hauptknotenmenge enthält 65.536 verteilte Integer-IDs.
Geprüft werden Wege mit 4, 32 oder 1.024 Knoten in vier Kontaktmustern.

Jeder Messblock prüft etwa eine Million Wegknoten; bei einem direkt am
Anfang ausgehenden Weg werden 500.000 früh abbrechende Aufrufe gemessen.
Die Reihenfolge alt/neu und neu/alt wechselt. Zehn Prozesse mit jeweils
sieben Messpaaren ergeben 70 Paare pro Fall. Einzelne Blöcke sind kurz und
streuen; angegeben ist der Median der gepaarten Zeitquotienten.

| Knoten je Weg | Kein Kontakt | Kontakt erst am Ende | Alle Knoten im Hauptlauf | Ausgang direkt am Anfang |
|---:|---:|---:|---:|---:|
| 4 | 0,56075 | 0,54215 | 0,56645 | 0,64595 |
| 32 | 0,51635 | 0,52245 | 0,49625 | 0,65185 |
| 1.024 | 0,53040 | 0,52485 | 0,52310 | 0,64000 |

Die Werte sind Zeit neu / Zeit alt. Die Laufzeit dieser Teilprüfung sinkt
damit je nach Fall im Median um 34,8–50,4 %. Die Ergebnisse werden vor
jeder Messreihe auf Identität geprüft.

```sh
cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_main_contact -- --ignored --nocapture
```

## Erwartung für DACH

Die gemessenen Prozentsätze gelten ausschließlich für die Kontaktprüfung.
Die gesamte Gewässerauswahl umfasst weitere Arbeit, darunter räumliche
Abfragen und das Aufbauen ihrer Ergebnismengen. Der Anteil dieser Teilprüfung
an den zuletzt gemessenen 109,25 s Gewässerauswahl ist nicht separat erfasst.
Eine Sekundenersparnis für DACH oder den gesamten Build wird deshalb nicht
aus dem lokalen Prozentwert abgeleitet.

Die bestehende Binärbindung invalidiert nach einem Neubau weiterhin einmalig
alte Caches. Ein DACH-Vergleich kann mit weiteren Änderungen gebündelt werden.
