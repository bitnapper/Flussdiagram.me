# Laufzeit der Gewässervorbereitung

Der Deutschland-Lauf aus `build-metrics(20261006-151149).json` benötigte 41.143,894 Sekunden insgesamt. Die Gewässerphase dauerte 40.281,194 Sekunden; die seriellen Vorbereitungen summierten sich auf 40.255,550 Sekunden. Die parallel verarbeiteten Gewässer benötigten aufsummiert 14.211,898 Sekunden. Diese Summen sind keine zusätzlichen Phasenzeiten und dürfen nicht zur verstrichenen Laufzeit addiert werden.

Die Vorbereitung durchsucht Wasserflächen, Brücken und Bauwerksrelationen jetzt über einmalig aufgebaute räumliche Bounding-Box-Indizes. Die bisherigen inklusiven Überschneidungsregeln bleiben bestehen, einschließlich punkt- und linienförmiger Bounding-Boxen. Brücken und Bauwerksrelationen werden weiterhin gegen die einzelnen Hauptlauf-Way-Bounding-Boxen geprüft; Wasserflächen gegen die gesamte Hauptlauf-Bounding-Box. Die anschließenden exakten Geometrieprüfungen und die Hydrologie bleiben unverändert. Die Menge der angeforderten Gewässer dient außerdem als konstanter Mitgliedschaftstest für Diagrammverweise.

Jeder Gewässereintrag in `build-metrics.json` enthält zusätzlich `preparation_phase_seconds` mit `subset_seconds`, `links_seconds` und `fingerprint_seconds`. Die bestehende `preparation_seconds` umfasst weiterhin die gesamte Vorbereitung einschließlich Cacheprüfung. Die drei Teilmessungen bilden deshalb nicht zwingend die gesamte Vorbereitungszeit ab.

## Vergleich am eigenen Build

Nach Übernahme der Änderung die Installation aktualisieren (`pip install -e '.[dev]'`) und denselben Deutschland-Build mit denselben PBF-Dateien, Optionen und 14 Jobs wie zuvor ausführen. Für einen vergleichbaren vollständigen Neubau weder `--resume` noch `--incremental` verwenden. Anschließend `dist-germany/build-metrics.json` sichern. Relevant sind `total_run_seconds`, `rivers_seconds`, `index_seconds` sowie die Summen der drei Vorbereitungsteilzeiten. Der zusätzliche Indexaufbau ist in `index_seconds` enthalten. Eine Reduktion der realen Deutschland-Laufzeit ist erst mit dieser Vergleichsmessung belegt.

Der nächste getrennte Optimierungsbereich ist `passages_seconds` bei großen Flüssen. Dieser wird durch die Vorbereitungskorrektur nicht geändert.

Seit Metrics-Schema 2 enthält `build-metrics.json` nur die 100 langsamsten Gewässer sowie die Summen aller Teilzeiten unter `river_time_totals`. Vollständige Einzelmessungen stehen verlustfrei in `build-metrics-details.json.gz`. Für eine Untersuchung weiterer Gewässer diese Datei zusätzlich sichern beziehungsweise hochladen.

## Weitere Datenausschnitt-Vorbereitung

Überleitungshinweise (`destination` beziehungsweise passende Member-Rollen) werden einmal für den regionalen Datensatz ermittelt und danach mit den berührten Relationen geschnitten. Damit entfällt eine Vollsuche durch sämtliche regionalen Relationen pro Gewässer. Die dreistufige Wasserweg-Nachbarschaft expandiert bereits besuchte Ways nicht erneut; Zahl der Suchrunden und Auswahlregeln bleiben gleich. Es gibt keinen neuen Cache vollständiger Gewässernachbarschaften oder Relationsabschlüsse.

`preparation_phase_seconds.subset_stages_seconds` enthält `main_members_seconds`, `neighborhood_seconds`, `spatial_candidates_seconds`, `connected_relations_seconds`, `boundary_structures_seconds` und `materialization_seconds`. Im kleinen Metrics-Report stehen deren Summen unter `river_time_totals.preparation_phase_seconds.subset_stages_seconds`. Diese Teilzeiten liegen innerhalb von `subset_seconds` und dürfen nicht zusätzlich dazu addiert werden.

Vergleich: 30 synthetische Netzwerke liefern exakt dieselben Datenausschnitte wie die vorherige Implementierung. Bei 100.000 Relationen und 300 Datenausschnitt-Abfragen benötigte die alte Suche 0,964 s und die neue 0,048 s; Indexaufbau 0,354 s beziehungsweise 0,440 s. Eine Einsparung beim Deutschland-Build ist noch nicht gemessen. Nach Übernahme denselben vollständigen Build mit unveränderten PBFs, 14 Jobs und ohne Wiederverwendung ausführen; für den Vergleich genügt zunächst die neue `build-metrics.json` zusammen mit den Report-Gesamtzahlen. Fingerprints, Hydrologie, Layout und Uploadskript sind nicht Teil dieser Änderung.

## Räumliche Paketabfragen

Brücken- und Bauwerkskandidaten werden für die Hauptlauf-Way-Bounding-Boxen in Paketen von höchstens 256 Abfragen gesucht. Identische Abfrageboxen werden vorher dedupliziert. Die Vereinigung aller Kandidaten und die inklusiven Überschneidungsprüfungen bleiben erhalten; eine einzige Gesamtbox wird für diese Objekte weiterhin nicht als Ersatz verwendet. Wasserflächen nutzen wie zuvor die gesamte Hauptlauf-Bounding-Box.

`subset_stages_seconds.spatial_query_stages_seconds` trennt `bounds_seconds`, `water_area_ways_seconds`, `bridges_seconds`, `water_area_relations_seconds` und `structure_relations_seconds`. Die Relationszeiten umfassen auch die Übernahme ihrer Mitglieder. Die Summen stehen in der kleinen Metrics-Datei unter `river_time_totals.preparation_phase_seconds.subset_stages_seconds.spatial_query_stages_seconds`. Sie sind Teil von `spatial_candidates_seconds` und keine zusätzlichen Laufzeiten.

Synthetisch mit 100.000 Objekten und 10.000 Abfragen: 0,184 s für Einzelabfragen versus 0,011 s für Pakete, identische Kandidaten. Vergleichstests decken mehrere Paketgrenzen, Randberührungen, degenerierte Boxen, Duplikate und leere Abfragen ab. 31 direkte Vergleiche mit der vorherigen Implementierung liefern identische Datenausschnitte. Die tatsächliche Einsparung im Deutschland-Build ist noch nicht gemessen. Für den nächsten Vergleich dieselbe PBF behalten; eine neue Geofabrik-Datei gegebenenfalls getrennt herunterladen und erst danach auf den neuen Datenstand wechseln.

## Wasserflächen-Abfrage ohne redundante Koordinatenprüfung

`STRtree.query` ohne geometrisches Prädikat liefert Kandidaten mit überlappenden Bounding-Boxen. Da der regionale Index bereits die Bounding-Boxen selbst enthält, wiederholte `BoundingBoxIndex.intersecting` dieselbe Überschneidungsprüfung für jeden Treffer in Python. Die Einzelabfrage übernimmt jetzt die Treffer-IDs direkt; Gebietsauswahl und inclusive Randkontakte bleiben erhalten. Die Paketabfragen werden durch diese Änderung nicht verändert.

Vergleichstests gegen die bisherige lineare Koordinatenprüfung decken zufällige Boxen, Randberührungen, punkt- und linienförmige Boxen sowie viele überlappende Flächen und eine Fläche ab, die die Abfrage vollständig enthält. Synthetisch: 100.000 gleichzeitig überlappende Flächen, 20 Abfragen, 0,737 s mit erneuter Python-Prüfung versus 0,160 s ohne diese, identische Treffer. Dieser dicht belegte Fall ist kein gemessenes Profil der realen Wasserflächen-Abfragen. Ob und wie stark die Änderung die 883,554 Sekunden Wasserflächen-Way-Abfrage aus dem letzten Deutschland-Build reduziert, muss der Vergleich mit derselben PBF zeigen. Lange Einzelmessungen können außerdem Ressourcen- und Laufzeiteffekte enthalten; die Beseitigung dieser Doppelprüfung allein erklärt sie nicht.

## Wiederverwendung der serialisierten Fingerprint-Einträge

Objekt-Hashes waren bereits zwischengespeichert, ihre ID/Hash-Paare wurden jedoch für jedes Gewässer erneut als JSON serialisiert. Der Cache speichert jetzt direkt die kanonisch codierten Paare. Die Signatur wird aus diesen Paaren und den unverändert serialisierten Links und Optionen zusammengesetzt. Das ergibt bytegenau dieselbe JSON-Eingabe und dieselbe Signatur wie bisher; Objekt-, Way- und Member-Reihenfolge sowie die Cache-Schema-Version bleiben erhalten. Der Cache gilt wie bisher für den während eines Builds unveränderten OSM-Datensatz. Es gibt keinen zusätzlichen Cache vollständiger Gewässersignaturen.

Kompatibilitätstests vergleichen mit der bisherigen Berechnung, einschließlich leerer Ausschnitte, gemeinsamer Objekte, unterschiedlicher Einfügereihenfolgen, Unicode und verschachtelter Optionen. Änderungen an Tags, Way-Reihenfolge und Relation-Member-Reihenfolge verändern weiterhin die Signatur. Synthetisch mit 100.000 bereits gehashten Nodes und 20 Signaturberechnungen: bisher 1,327 s, jetzt 0,455 s; identische Signaturen. Die reale Fingerprint-Zeit des letzten Deutschland-Laufs betrug aufsummiert 1.096,296 s. Die tatsächliche Einsparung muss ein Lauf mit derselben PBF, 14 Jobs und ohne Wiederverwendung zeigen.

Die Wasserflächen-Ausreißer des letzten Laufs (Schaale 47,098 s, Riedgraben 37,160 s, Rotbühlbach 23,662 s) sind mit den bestehenden Teilzeitmessungen nicht ursächlich erklärt. Die nachfolgende Materialisierung dauert dort lediglich 0,041 s, 0,003 s beziehungsweise 0,001 s. Das belegt weder einen großen Trefferumfang noch eine bestimmte Ursache wie Garbage Collection oder Ressourcenengpässe. Die Auswahlregeln werden deshalb nicht weiter verändert.
