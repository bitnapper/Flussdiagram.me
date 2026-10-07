# Laufzeit der Gewässervorbereitung

Der Deutschland-Lauf aus `build-metrics(20261006-151149).json` benötigte 41.143,894 Sekunden insgesamt. Die Gewässerphase dauerte 40.281,194 Sekunden; die seriellen Vorbereitungen summierten sich auf 40.255,550 Sekunden. Die parallel verarbeiteten Gewässer benötigten aufsummiert 14.211,898 Sekunden. Diese Summen sind keine zusätzlichen Phasenzeiten und dürfen nicht zur verstrichenen Laufzeit addiert werden.

Die Vorbereitung durchsucht Wasserflächen, Brücken und Bauwerksrelationen jetzt über einmalig aufgebaute räumliche Bounding-Box-Indizes. Die bisherigen inklusiven Überschneidungsregeln bleiben bestehen, einschließlich punkt- und linienförmiger Bounding-Boxen. Brücken und Bauwerksrelationen werden weiterhin gegen die einzelnen Hauptlauf-Way-Bounding-Boxen geprüft; Wasserflächen gegen die gesamte Hauptlauf-Bounding-Box. Die anschließenden exakten Geometrieprüfungen und die Hydrologie bleiben unverändert. Die Menge der angeforderten Gewässer dient außerdem als konstanter Mitgliedschaftstest für Diagrammverweise.

Jeder Gewässereintrag in `build-metrics.json` enthält zusätzlich `preparation_phase_seconds` mit `subset_seconds`, `links_seconds` und `fingerprint_seconds`. Die bestehende `preparation_seconds` umfasst weiterhin die gesamte Vorbereitung einschließlich Cacheprüfung. Die drei Teilmessungen bilden deshalb nicht zwingend die gesamte Vorbereitungszeit ab.

## Vergleich am eigenen Build

Nach Übernahme der Änderung die Installation aktualisieren (`pip install -e '.[dev]'`) und denselben Deutschland-Build mit denselben PBF-Dateien, Optionen und 14 Jobs wie zuvor ausführen. Für einen vergleichbaren vollständigen Neubau weder `--resume` noch `--incremental` verwenden. Anschließend `dist-germany/build-metrics.json` sichern. Relevant sind `total_run_seconds`, `rivers_seconds`, `index_seconds` sowie die Summen der drei Vorbereitungsteilzeiten. Der zusätzliche Indexaufbau ist in `index_seconds` enthalten. Eine Reduktion der realen Deutschland-Laufzeit ist erst mit dieser Vergleichsmessung belegt.

Der nächste getrennte Optimierungsbereich ist `passages_seconds` bei großen Flüssen. Dieser wird durch die Vorbereitungskorrektur nicht geändert.

Seit Metrics-Schema 2 enthält `build-metrics.json` nur die 100 langsamsten Gewässer sowie die Summen aller Teilzeiten unter `river_time_totals`. Vollständige Einzelmessungen stehen verlustfrei in `build-metrics-details.json.gz`. Für eine Untersuchung weiterer Gewässer diese Datei zusätzlich sichern beziehungsweise hochladen.
