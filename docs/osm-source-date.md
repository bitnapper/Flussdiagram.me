# OSM-Datenstand im Impressum (#439)

Der native regionale Website-Build liest je Eingabe-PBF mit `osmium fileinfo -g
header.option.osmosis_replication_timestamp` den Header-Zeitstempel. Es wird
kein zusätzlicher vollständiger PBF-Durchlauf ausgeführt. Der Zeitstempel
bezeichnet den OSM-Datenstand, nicht die Downloadzeit, Dateimodifikation oder
Buildzeit. Alle Eingaben erscheinen separat mit Dateiname und UTC-Zeit.
Fehlende, ungültige oder nicht lesbare Zeitstempel bleiben ausdrücklich unbekannt.

Der separate Build-Zeitstempel in UTC bezeichnet die Erstellung der
veröffentlichten Website durch den nativen Regionalbuild. Ein inkrementeller
Lauf, der dieselbe Website wiederverwendet, behält den Zeitstempel. Bei
`make website` bleibt er auch dann erhalten, wenn mit `--pbf-input` der
OSM-Datenstand nachgetragen wird.

Die beiden Abschnitte liegen zwischen `OSM_DATA_START` und `OSM_DATA_END`
beziehungsweise `BUILD_TIME_START` und `BUILD_TIME_END` in `impressum.html`.
Individuelle Kontaktangaben bleiben erhalten. Ältere Ausgaben ohne gespeicherten
Build-Zeitstempel zeigen bis zur nächsten nativen Website-Finalisierung keinen
geschätzten Wert an.

Die Anzeige wird bei der nächsten nativen Website-Finalisierung erzeugt.
Tests decken UTC-Datumsvalidierung, mehrere Eingaben, fehlende Zeitstempel,
HTML-Escaping und die Übernahme der Angaben bei einer Website-Aktualisierung ab.
