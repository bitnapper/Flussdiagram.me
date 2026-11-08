# Ungenutzte Vorbereitung nach der dritten Erweiterungsrunde

Die regionale Auswahl erweitert die Hauptknoten in genau drei Runden um
benachbarte Wege mit einem nicht leeren waterway-Tag. Bisher wurden auch nach
der letzten Runde noch die neu hinzugekommenen Wege ermittelt, die besuchten
Wege aktualisiert und deren Knoten für eine nächste Runde gesammelt.
Eine vierte Runde liest diese Daten jedoch nie.

Nach dem Zusammenführen der Wege in der dritten Runde endet die Erweiterung
jetzt unmittelbar. Die ersten beiden Runden behalten ihre bisherige
Mengenbehandlung und Reihenfolge. Es entfallen ausschließlich die danach
unbenutzten Verwaltungsdaten. Die Erweiterung ist als private Funktion
abgetrennt, sodass Tests und Benchmark den tatsächlich verwendeten Ablauf
ohne Geometrie- oder PBF-Import aufrufen können.

Die Regressionstests prüfen die Grenze von drei Runden, Verzweigungen, Zyklen,
nicht wasserführende Nachbarn, leere und fehlende Startknoten sowie
kollidierende und vorzeichenbehaftete Extrem-IDs. Sie vergleichen mit dem
vorherigen Ablauf sowohl die exakte Wegreihenfolge als auch die
Speicherkapazität der Ergebnismenge.

## Lokale Messung

Release-Benchmark mit Rust 1.99.1 am 8. November 2026. Der Referenzablauf
entspricht dem Stand nach #605 und verwendet bereits dessen kompaktere
Nachbarschaften. Der Vergleich isoliert also die zusätzliche Änderung.

Das synthetische Netz enthält 20.000 Wege mit jeweils 17 Knoten; jeder elfte
Weg besitzt statt eines waterway-Tags ein highway-Tag. Für die Startauswahl
werden 1, 16 oder 256 verteilte wasserführende Wege gewählt. Wie im echten
Aufrufer ist die Ergebnismenge zu Beginn bereits mit den Hauptwegen gefüllt;
die Startknoten werden in derselben CPython-kompatiblen Reihenfolge gebildet.

Gemessen werden das Kopieren der Ausgangswegemenge und die vollständigen
drei Erweiterungsrunden. Die übrige regionale Auswahl, Geometrieabfragen,
Fingerprints und Dateiprüfungen gehören nicht zu dieser Messung.
Je Messpaar wird rund eine Million Hauptknoten über wiederholte Auswahlen
verarbeitet. Alt/neu und neu/alt wechseln sich ab. Drei getrennte Prozesse
mit jeweils sieben Messpaaren ergeben 21 Paare je Auswahlgröße.

| Hauptwege | Median des Zeitquotienten neu/alt | Kürzere Phasenzeit |
|---:|---:|---:|
| 1 | 0,9150 | 8,5 % |
| 16 | 0,8799 | 12,0 % |
| 256 | 0,8924 | 10,8 % |

Einzelne Messpaare streuen; die Tabelle zeigt den Median der gepaarten
Zeitquotienten. Die Ergebnisreihenfolge wird vor jeder Messreihe verglichen.

```sh
cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_last_frontier -- --ignored --nocapture
```

## Erwartung für DACH

Pro Auswahl entfällt der ungenutzte Aufbau der nächsten Knotenmenge nach der
letzten Erweiterungsrunde, einschließlich ihrer vorherigen Mengendifferenz
und Aktualisierung der besuchten Wege. Die drei tatsächlich verwendeten
Erweiterungen bleiben erhalten. Es wird kein zusätzlicher Cache angelegt.

Die 8,5–12,0 % gelten für diese Teilphase. Daraus wird keine gleiche Reduktion
der gesamten Gewässerauswahl oder des Builds abgeleitet. Eine konkrete
DACH-Sekundenersparnis ist bislang nicht gemessen.

Für einen gemeinsamen DACH-Vergleich können #605 und diese Änderung vor
dem nächsten Neubau zusammengeführt werden. Wegen der bestehenden
Binärbindung ist zunächst ein Cacheaufbau nötig; anschließend wird mit
unveränderten Eingaben und derselben Binärdatei gemessen.
