# Gezielter A/B-Vergleich nach dem DACH-Lauf mit #542

Der reale Lauf mit neu gebauter Binary benötigte bis zum Ende der Gewässerloop
5246,4 s gegenüber 4608,9 s bei #541. Die summierte `side_networks`-Zeit stieg
von 2398,93 auf 2681,85 s; zugleich stieg der protokollierte Swap des
Modellprozesses von maximal 2 MiB auf 5365,7 MiB. Das belegt keinen isolierten
Effekt der Index-Wiederverwendung. Auch andere Phasen waren langsamer.

`scripts/diagnose-side-routes.py` bereitet deshalb einen gezielten Vergleich
mit derselben Binary vor. Es verändert keine produktiven Buildpfade und
schreibt nicht in `dist-dach`.

## 1. Gewässer aus dem vorhandenen Bericht auswählen

Im Repository und der vorhandenen Python-Umgebung:

```sh
python scripts/diagnose-side-routes.py select \
  --build-report dist-dach/build-report.json \
  --output side-route-selection.json
```

Alternativ akzeptiert `--build-report` eine gzip-komprimierte Kopie (`.gz`).
Der Scanner liest blockweise und behält höchstens eine Gewässerzeile; große
QA- und andere Berichtsteile werden übersprungen. Es wird kein zusätzlicher
Python-Parser installiert. Er benötigt den abgeschlossenen Schema-127-Bericht
mit frisch gemessenen Phasen, nicht den Bericht eines reinen Cache-Laufs.

Die Standardauswahl enthält höchstens fünf eindeutige IDs:

- Je einen erfolgreichen frisch berechneten Fall mit der größten Summe seiner
  Phasenzeiten in den Positionen 2401–2500, 5501–5600 und 5601–5900.
- Die zwei insgesamt langsamsten erfolgreichen `side_networks`-Fälle.

Positionen sind **einsbasiert in der Reihenfolge des Berichts**, einschließlich
übersprungener/fehlerhafter Einträge. Sie entsprechen den Fortschrittszählern des
Builds. Die Fenster stammen aus dem vorliegenden Log, nicht aus einer allgemeinen
Heuristik. Die Auswahl ist eine Kandidatenliste: Der Report hat keine
Speichermessung je Gewässer und identifiziert damit keinen bewiesenen Verursacher.
Summierte Phasen können verschachtelt sein und sind keine Gesamt-Wandzeit.
Fehlende Fenster werden in `missing_windows` ausgewiesen. IDs, Positionen,
Auswahlgründe und Quellbericht-Hash stehen in der kleinen Ausgabedatei.

## 2. Auswahl mit derselben Binary vergleichen

Die Binary muss #542 enthalten. Für diesen reinen Diagnosehelfer ist kein neuer
Rust-Build notwendig, wenn der zuletzt erfolgreich verwendete #542-Build noch
vorliegt. Die bisherige DACH-PBF unverändert verwenden:

```sh
PYTHONPATH=src python scripts/diagnose-side-routes.py run \
  --selection side-route-selection.json \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --worker rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry \
  --native-cache-mib 18830 \
  --runs 2 \
  --work-dir side-route-ab
```

`osmium` wird über PATH gesucht; bei Bedarf `--osmium-command` angeben. Die
18830 MiB sind ein internes Schätzbudget, keine RSS-Grenze. Auswahl und
Arbeitsordner müssen neu sein; vorhandene Ergebnisse werden nicht überschrieben.
Der Einzelaufruf-Timeout beträgt 1800 s und ist über `--timeout` anpassbar.

Zuerst wird die PBF einmal importiert, der Regionalindex aufgebaut und jedes
gewählte Teilnetz direkt durch Rust in eine Datei exportiert. Die Datensatzanzahlen
müssen zum Quellbericht passen; gleiche Anzahlen beweisen aber nicht dieselbe
Original-PBF. Der aktuelle PBF-Hash wird für die Vergleichsprovenienz gespeichert.
Danach endet dieser Vorbereitungsprozess, bevor ein Messprozess startet.

Jede Variante jedes Gewässers startet in einem **frischen Rust-Worker**, lädt
identische Teilnetzdaten und berechnet `start`, `features`, `connections` und
`transfers`. Nur `reuse_routes` unterscheidet sich: erst aus/an, im zweiten Paar
an/aus. Keine Wiederverwendung von Modell-Ergebnissen zwischen Messungen. Der
Zustand wird an derselben Stelle ersetzt, ohne zusätzlich ein zweites vollständiges
Präfixmodell im Rust-Store zu halten. Betriebssystem-Dateicaches werden nicht
geleert; die erste Messung bleibt enthalten.

Gemessen wird die komplette `side_networks`-Operation einschließlich RPC-Antwort,
aber ohne Import, Präfixaufbau, Hashprüfung und spätere Finalisierung. RSS, Swap
und Major-Page-Fault-Zähler werden aus `/proc` vor/nach der Phase sowie mit 20 ms
Abstand gelesen. `VmHWM` enthält auch Import und Präfixaufbau; ein höherer HWM ist
nicht automatisch ein während dieser Phase entstandener Peak. Sehr kurze Peaks
können zwischen Stichproben liegen. Ohne `/proc` bleiben Speicherfelder leer.
Es wird ausschließlich der Rust-Worker gemessen, nicht der Python-Elternprozess
oder das gesamte System.

Vollständige Modellzustände vor und nach `side_networks` sowie nach
`branches`/`finalize` werden kanonisch gehasht und zwischen allen Wiederholungen
verglichen. Das ist Modellparität, kein separater Vergleich gerenderter Dateien.
Der isolierte Lauf setzt keine regionalen Querverlinkungen und enthält keinen
Gebietsindex, keine Veröffentlichung und keine anderen parallelen Gewässer.
Er untersucht deshalb den Optimierungseffekt am gleichen Teilnetz, **nicht** den
absoluten Speicherbedarf oder alle Speicherursachen des Gesamtbuilds.

Das Ergebnis steht in `side-route-ab/comparison.json`. Es enthält Rohmessungen,
Mediane, Worker-PIDs, Eingabe-/Teilnetz-/Modellhashes und Auswahlprovenienz.
Bei Abweichung oder Fehler bleibt ein Bericht mit `completed: false` und den
bisherigen Messungen erhalten. `completed: true` setzt gleiche Modellhashes und
unveränderte Eingaben voraus. Diese kleine JSON-Datei und
`side-route-selection.json` genügen zur Auswertung; Teilnetzdateien bleiben lokal.

## Prüfung

15 lokale Standardbibliothek-Tests prüfen Auswahl, gzip, blockübergreifendes
Überspringen, ungültige/trunkierte Berichte, Überschreibschutz, Speicherfelder,
frische Worker, wechselnde Reihenfolge, in-place Modellübergabe und unvollständige
Berichte bei Modell-/Datensatzabweichung. Worker-Tests verwenden Testdoubles.
Ein echter Rust/PBF-End-to-End-Lauf dieses Helfers und der DACH-A/B-Vergleich
stehen noch aus; daraus werden noch keine Performancebehauptungen abgeleitet.
