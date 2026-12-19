# PBF-Tag-Reihenfolge direkt im nativen Import

Die native Regionalvorbereitung benötigt keinen zusätzlichen XML-Strom für
Tag-Schlüssel mehr. Der PBF-Import liest beim ohnehin nötigen Dekodieren die
Schlüsselfolgen der Primitive-Gruppen, bevor die Objektbibliothek sie in
sortierte Tag-Maps übernimmt. Koordinaten und OSM-Objekte dekodiert weiterhin
dieselbe Bibliothek. Die Reihenfolge von einfachen Nodes, dichten Nodes, Ways
und Relationen bleibt erhalten.

Die bisherigen CLI-Optionen reichen aus:

```sh
flussdiagramme-regional-build --pbf-input niedersachsen.osm.pbf \
  --output dist-native --jobs 1 --model-backend native --regional-backend native \
  --structural-qa-backend rust --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

## Besitz, Reihenfolge und Speicherbudget

Nur Schlüsselfolgen, die von der kanonischen Sortierung abweichen, bleiben
zusätzlich in Rust erhalten. Tag-Werte werden dafür nicht dupliziert. Beim
Zusammenführen mehrfach vorkommender Nodes und Ways innerhalb eines Extrakts
bleibt die erste Position eines Schlüssels erhalten; neue Schlüssel werden
angehängt. Ein späterer Extrakt ersetzt die früheren Tags und ihre Reihenfolge
vollständig. Relationen werden bei jedem Vorkommen ersetzt. Kanonische oder
leere Ersatz-Tags entfernen eine alte Ausnahme.

Die zusätzliche Speicherung ist ausdrücklich auswählbar:
`RustWorkerSession.import_pbf(..., preserve_tag_order=True)` erfasst die
Schlüsselfolgen. Die native Regionalvorbereitung wählt dies automatisch aus.
Die bestehenden Importmodi ohne diese Option speichern keine Ausnahmen.
JSON-Dataset-Importe besitzen diese PBF-Provenienz ebenfalls nicht.

`dataset_records(..., preserve_tag_order=True)` ergänzt bei abweichenden
Records eine `tag_keys`-Liste. Die `tags`-Map bleibt auf dem Draht kanonisch;
der Python-Adapter prüft die Schlüsselliste und stellt die ursprüngliche
Reihenfolge vor dem Aufbau der gezielten Adapterobjekte wieder her. Ohne
Option bleibt die bisherige Record-Antwort unverändert. Fehlt die erfasste
Provenienz, wird die ausdrückliche Anforderung als lesender Anwendungsfehler
abgelehnt; es wird keine ursprüngliche Reihenfolge vorgetäuscht.

Die Schlüsselfolgen gehören zum gehaltenen Datensatz und werden bei nativen
Fluss-Teildatensätzen für deren Objekte übernommen. Ihre Map-, Vektor- und
Stringkapazitäten gehen in die bestehende Retained-Speicherschätzung ein.
Ein zu großes neues Dataset wird vor der Übernahme abgelehnt; das bisherige
Dataset, dessen Index und fremde Handles bleiben erhalten. Drop und Ersetzung
geben auch diese Daten frei. Die Schätzung ist weiterhin kein RSS-Messwert.

Die Schlüsselaufnahme validiert Paarlängen, Stringindizes, UTF-8 sowie
Begrenzer und Paarung dichter Node-Tags. Fehler führen nicht zu einem
zusätzlichen Python-Import oder einem stillen Rückfall. Während des
Dekodierens existieren zusätzliche, auf die aktuelle Primitive-Gruppe
begrenzte Schlüsselfolgen; große Objekte und Gruppen benötigen entsprechend
Speicher. osmium-interne Durchläufe und die gesonderte Gebietsgrenzenaufnahme
werden durch diese Änderung nicht entfernt.

## Prüfung

Neue Rust-Tests prüfen gemischte Gruppen, einfache und dichte Nodes, leere und
doppelte Schlüssel, ungültige Tags, Zusammenführung, Ersatz, Teilmengen und
Speicherabrechnung. Die Python/PBF-Tests vergleichen echte gefilterte PBFs mit
dem bisherigen XML-Loader, einschließlich Unicode, überlappender Extrakte,
doppelter Objekte, explizit fehlender Provenienz und abgelehnter Ersetzung bei
knappem Budget. Die Regionaltests verbieten nun auch jeden Aufruf des
Python-PBF-Lesers während der nativen Vorbereitung.

521 gezielte Python-Tests und 44 Rust-Tests bestehen, darunter 13 neue
Python/PBF-Fälle und vier neue Rust-Tests. rustfmt und Clippy für alle Targets
mit `-D warnings` bestehen. Die gesamte Python-Suite wurde nicht erneut
ausgeführt. GitHub-CI ist auf Nutzerwunsch keine Abschlussbedingung.

## Reale Niedersachsen-Prüfung

Eine frische bisherige Version aus #444 und die neue Version verarbeiten
sequenziell dieselbe Geofabrik-PBF vom 15.10.2026. Beide erzeugen Elbe, Oker
und Mühlengraben mit einem Job und Metro-Layout: drei neue Diagramme, keine
Wiederverwendung, keine Fehler, 12.089 Kataloggewässer.

Alle 475 veröffentlichten Dateien sind bytegleich, sowohl zwischen den
nativen Versionen als auch mit der gesicherten Python-Referenz. Dazu gehören
Gebietszuordnung, Wasserflächen, Kacheln und Objektindex. Zeitberichte und
Backend-Cachezustände sind ausgenommen; fachliche Berichtsfelder stimmen
überein. Dies prüft drei Diagramme, nicht alle 12.089 Katalogdiagramme.

| Frischer Einzellauf | CLI-Zeit | Abgetasteter Prozessbaum-Peak-RSS |
| --- | ---: | ---: |
| #444 mit XML-Schlüsselstrom | 103,97 s | 4,38 GiB |
| Native Schlüsselaufnahme | 74,95 s | 4,25 GiB |

Der bisherige Schlüsselstrom benötigt 25,22 s und entfällt vollständig.
Der native Import einschließlich Schlüsselaufnahme benötigt 8,04 s statt
7,99 s. Auch andere Stufen variieren; nicht die gesamte Zeitdifferenz ist
dieser Änderung zuzurechnen. Je Version liegt nur ein Messpunkt vor, kein
abwechselnder wiederholter Vergleich. Ein allgemeiner Zeit- oder RAM-Vorteil
wird daraus nicht abgeleitet. Python bleibt Standard.

Der korrigierte Sampler ordnet die hostseitigen `/proc`-PIDs über den
Elternprozess zu und verwechselt sie nicht mit namespace-lokalen
`Popen.pid`-Werten. Er umfasst die CLI und alle Kindprozesse einschließlich
Rust/osmium. 50-ms-RSS-Summen können gemeinsame Seiten mehrfach zählen und
kurze Spitzen verpassen. Während der akzeptierten Läufe laufen keine
anderen Builds oder Tests; beide enden ohne Speicherschutzabbruch.

Quell-, Worker-, Eingabe- und Artefakthashes, CLI-Argumente, PID-Zuordnung und
Sampler stehen im
[Nachweis](migration-proofs/niedersachsen-native-tag-order-20261017.json).
