# Build-Ausgabe und Abschlussstatistik

Der produktive Rust-Build über `make build` / `make incremental` zeigt ohne
Zusatzoption nur Start, Speicherbudget, wichtige Phasenwechsel, höchstens einmal
pro Minute einen Flussfortschritt sowie den Abschluss. Der erste und der letzte
Fortschritt bleiben sichtbar. Bekannte Diagnosezeilen werden im CLI-Adapter
gefiltert; unbekannte Meldungen und Fehlermeldungen bleiben sichtbar.

```sh
make incremental ARGS="--native-cache-mib auto --jobs auto --stats"
make incremental ARGS="--native-cache-mib auto --jobs auto -v --stats"
make incremental ARGS="--quiet --stats"
```

`-v` / `--verbose` zeigt die bisherige ausführliche Rust-Ausgabe einschließlich
Speicherständen und Timing-Intervallen. Es aktiviert nicht automatisch den
separaten, umfangreichen Memory-Trace. `--quiet` unterdrückt laufende Meldungen;
der Abschluss bleibt erhalten, bei fatalen Fehlern wird der begrenzte stderr-Tail
ausgegeben. `--quiet` und `-v` schließen sich aus. `--stats` ist davon unabhängig.
Die neuen Optionen gelten für `--build-engine rust`; der Python-Fallback lehnt
sie ausdrücklich ab. Direkte Aufrufe des Rust-Workers bleiben unverändert.

Die Abschlussübersicht unterscheidet immer zwischen neu gerenderten und
wiederverwendeten Flüssen. Sie nennt Fehler, Zurückstellungen und Prüfbedarf,
stehende Gewässer, Website-Pfad und Laufzeit. Ein Cache-Treffer wird nicht mehr
als neues Rendering bezeichnet. `--stats` ergänzt die Details:

- Gesamtdauer des CLI-Aufrufs einschließlich Übernahme des Rust-Reports;
- verarbeitete Flussziele, neue Ergebnisse, Cache-Treffer, Fehler und Reviewfälle;
- Anzahl und Cache-Status stehender Gewässer;
- vorhandene Import-, Index-, QA-, Modell- und Finalisierungszeiten;
- Batch-Wandzeiten und separat die überlappenden Worker-Phasensummen;
- die zehn langsamsten Flüsse des aktuellen Laufs mit ID, Name und Status.

Die Rangliste verwendet die gemessenen Phasensummen. Sie schließt Cache-Treffer
und zurückgestellte Ziele aus. Die Unterphasen der Veröffentlichung werden
nicht zusätzlich zur umschließenden Veröffentlichungsphase gezählt. Es handelt
sich nicht um CPU-Zeiten oder um den Beitrag eines Flusses zur Gesamtlaufzeit:
Worker laufen parallel. Zeiten verschiedener Ebenen dürfen nicht addiert werden.
Für stehende Gewässer liegt bisher nur die gemeinsame Veröffentlichungszeit vor,
keine individuelle Rangliste. Fehlende Messwerte werden nicht erfunden.
Leere Modellphasen und Ranglisten werden nicht ausgegeben. Die rohe
`waterbody publication timing`-Diagnose erscheint nur mit `-v`.

Bei `BUILD_CATCHMENTS=nlwkn` erscheint die gesamte Abschlussübersicht einschließlich
optionaler Statistik **nach dem GKZ-Import**. Native Laufzeit, GKZ-Laufzeit und
Gesamtdauer bleiben getrennt erkennbar, auch ohne `--stats`. Dazu übergibt der
CLI-Adapter dem Wrapper ausschließlich den kleinen formatierten Abschlusstext
über eine private temporäre Datei (`FLUSSDIAGRAMME_BUILD_SUMMARY`); der große
Build-Report wird dafür nicht erneut geladen. Ohne GKZ-Nachlauf erscheint die
Übersicht direkt nach dem nativen Build.

Ein fehlgeschlagener Build startet keinen GKZ-Import. Scheitert der GKZ-Import,
bleiben die native Abschlussübersicht und der GKZ-Fehlerstatus sichtbar; der
Fehlerstatus wird weitergegeben. Ein fehlender frischer Abschlusstext wird als
Fehler behandelt, statt eine alte Übersicht auszugeben.

## Fortschritt im Terminal und in Logs

Zähler wie `GKZ-Prüfung: 45000/122729 Gewässer …` und der NLWKN-Downloadfortschritt überschreiben im Terminal
dieselbe Zeile. Vor normalen Meldungen und Fehlern wird die Fortschrittszeile
abgeschlossen. Auch der Benachrichtigungs-Wrapper berücksichtigt dies: Seine
Ausgabeumleitung rendert Fortschritt im Terminal und protokolliert gleichzeitig
normale Textzeilen ohne zusätzliche Steuerzeichen.

Bei Umleitung in eine Datei oder eine externe Pipe gibt es keine Wagenrückläufe
oder ANSI-Sequenzen. Wiederholte Zähler erscheinen dann höchstens einmal pro
Minute; der erste und ein gemeldeter vollständiger Zähler bleiben sichtbar.
`-v` behält jede Fortschrittszeile bei. `--quiet` unterdrückt auch laufende
GKZ-Meldungen, während Abschluss und Fehlerstatus erhalten bleiben. Der direkte
Aufruf von `flussdiagramme-catchments` unterstützt dieselben Ausgabemodi.

Die Darstellung nutzt vorhandene Reports und Zeitmessungen. Die Top-10-Auswahl
hält nur zehn zusätzliche Kandidaten; es werden keine Geometrien kopiert und
keine weiteren Worker gestartet. Native Speicherbudgets, Gewässer-Checkpoints
und Renderverhalten bleiben unverändert. Ein Rust-Neubau ist nicht erforderlich.
Der separate GKZ-Cache bindet weiterhin den gesamten Python-Implementierungscode;
nach dessen Änderung kann einmalig eine erneute GKZ-Aufbereitung nötig sein.
Ein
Geschwindigkeitsgewinn durch diese Änderung wird nicht
behauptet. Für spätere Optimierungen zuerst einen vergleichbaren Lauf mit
`--stats` und bei Bedarf `-v` verwenden; Laufzeit und RAM/Swap gemeinsam prüfen.
