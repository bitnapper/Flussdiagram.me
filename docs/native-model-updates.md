# Atomare Modellfeld-Updates

Die sechs gehaltenen Modellstufen lesen ihren Zustand nun per Referenz und
liefern nur ihre neu berechneten Felder zurück. Der normale native Aufbau
speichert unter demselben Handle; dabei werden unveränderte Modellfelder
weder kopiert noch erneut für die JSON-Größenabrechnung serialisiert.

Der Worker berechnet zuerst alle Felder, prüft die Zielart und die gesamte
neue Byteabrechnung einschließlich des Datensatzspeichers. Erst danach
werden die Felder und Zähler gemeinsam übernommen. Rechenfehler und
Speicherlimitfehler erhalten den alten Zustand. Ein eigener Zielhandle
kopiert den Quellzustand weiterhin, damit unabhängige Präfixe erhalten bleiben.

Die exakte JSON-Größe ergibt sich aus der bisherigen Größe und den
serialisierten alten/neuen Feldwerten. Bei neuen Feldern kommen maskierter
Schlüssel, Doppelpunkt und gegebenenfalls Komma hinzu. UTF-8 und maskierte
Zeichen werden mit demselben JSON-Serializer gemessen wie bisher.

Neue Rust-Tests prüfen Byteabrechnung mit Unicode/Maskierung und leeren
Objekten, getrennte Zielhandles, unveränderte Zustände nach Limitfehlern
sowie fehlgeschlagene Stufenberechnung.

Die temporäre Umgebung wurde während des Builds zurückgesetzt. Der gesicherte
Commit wurde vollständig wiederhergestellt; alle 562 Blob-Prüfsummen stimmen.
Der zuvor gestartete Build wird nicht als abgeschlossen gezählt. Frischer
Release-Build, 38 Rust-Tests, Clippy für alle Targets mit `-D warnings` und
rustfmt bestehen nach der Wiederherstellung.

Quellcommit: `23f3004e9722a0ffd3d7eef3ed348248585a3886`, Tree:
`d506a6558c03cd0270f597c90c4deb5f895c4162`. GitHub-CI ist auf Nutzerwunsch keine Abschlussbedingung.

## Erweiterte lokale Prüfung

769 Tests mit dem frischen Release-Worker bestehen (86,25 s): alle Modellstufen,
vollständiger nativer Einstieg, CLI-/Regionalintegration, Worker-Protokoll und
gehaltene Hauptpfade. Sie prüfen auch getrennte Präfixe, wiederholte Stufen
und Datensatz-Snapshot-Fehler. Die gesamte Python-Suite wurde für diese
begrenzte native Zustandsänderung nicht erneut ausgeführt.

## Reale Niedersachsen-Auswahl

Die gleiche Geofabrik-PBF `niedersachsen-261015.osm.pbf` wurde erneut geladen
und ihre SHA-256 vor und nach dem Lauf bestätigt. Ein Worker, Metro-Layout,
Elbe Q1644, Oker Q701512 und Mühlengraben Q89992007: drei neu erzeugte
Diagramme, keine Wiederverwendung, keine Fehler, 12.089 Kataloggewässer.
Alle neun Diagrammdateien (JSON/SVG/GeoJSON), Manifest, Gesamtkatalog und
Web-Index stimmen bytegenau mit den gesicherten Python-SHA-256-Werten überein.

Der neue Einzellauf benötigt 123,09 s CLI-Gesamtzeit; davon 52,11 s PBF-Laden,
12,15 s Indexphase und 22,42 s Abschlussphase. Elbe/Oker/Mühlengraben benötigen
21,61 / 9,54 / 0,29 s. Die abgetastete Prozessbaum-RSS-Spitze beträgt
5.668.470.784 Bytes (5,28 GiB). Der Speicherwächter wurde nicht ausgelöst;
während der Messung liefen keine Builds/Tests parallel.

Der vorherige native Einzellauf benötigte 183,91 s und rund 5,30 GiB, die
historische Python-Baseline 114,58 s und 4,19 GiB. Die neue Umgebung und die
Lade-/Index-/Abschlusszeiten unterscheiden sich. Die gesamte Zeitdifferenz
darf deshalb nicht der Zustandsänderung zugerechnet werden. Ein alter/neuer
abwechselnder isolierter Vergleich wurde nicht durchgeführt: Bisheriger
Worker und gespeicherter Elbe-Teildatensatz gingen beim Reset verloren.
Es wird keine umfassende native Leistungs- oder RAM-Abnahme behauptet.
Python bleibt Standard.

RSS ist die alle 50 ms abgetastete Summe des Regional-Prozessbaums einschließlich
osmium und Rust; gemeinsame Seiten können mehrfach zählen und kurze Spitzen
fehlen. Die Auswahl umfasst drei Diagramme, nicht alle Katalogdiagramme.
Vollständige Mess-/Quell-/Worker-/Eingabe-/Artefaktnachweise:
`migration-proofs/niedersachsen-model-updates-20261016.json`.
