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

`--stats` ergänzt nach dem nativen Lauf:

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

Bei `BUILD_CATCHMENTS=nlwkn` misst der bestehende Wrapper mit `--stats` zusätzlich
den GKZ-Schritt und meldet danach die Gesamtdauer einschließlich GKZ-Import.
Die native Statistik davor ist ausdrücklich ohne diesen nachgelagerten Schritt.
Ein fehlgeschlagener Build startet keinen GKZ-Import; dessen Fehlerstatus wird
weitergegeben. Ohne `--stats` bleibt die bisherige Wrapper-Ausführung erhalten.

Die Darstellung nutzt vorhandene Reports und Zeitmessungen. Die Top-10-Auswahl
hält nur zehn zusätzliche Kandidaten; es werden keine Geometrien kopiert und
keine weiteren Worker gestartet. Speicherbudgets, Caches und Renderverhalten
bleiben unverändert. Ein Geschwindigkeitsgewinn durch diese Änderung wird nicht
behauptet. Für spätere Optimierungen zuerst einen vergleichbaren Lauf mit
`--stats` und bei Bedarf `-v` verwenden; Laufzeit und RAM/Swap gemeinsam prüfen.
