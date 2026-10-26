# OSM-Datenstand im Impressum (#439)

Der native regionale Website-Build liest je Eingabe-PBF mit `osmium fileinfo -g
header.option.osmosis_replication_timestamp` den Header-Zeitstempel. Es wird
kein zusätzlicher vollständiger PBF-Durchlauf ausgeführt. Der Zeitstempel
bezeichnet den OSM-Datenstand, nicht die Downloadzeit, Dateimodifikation oder
Buildzeit. Alle Eingaben erscheinen separat mit Dateiname und UTC-Zeit.
Fehlende, ungültige oder nicht lesbare Zeitstempel bleiben ausdrücklich unbekannt.

Die Ausgabe ersetzt ausschließlich den Abschnitt zwischen `OSM_DATA_START` und
`OSM_DATA_END` in `impressum.html`. Individuelle Kontaktangaben bleiben erhalten.
Eigene Vorlagen ohne diese Marker bleiben unverändert. Der Python-Fallback und
reine Kopien der unverarbeiteten Webressourcen zeigen den unbekannten Datenstand;
sie erhalten keinen erfundenen Zeitstempel.

Die Änderung wird bei der nächsten nativen Website-Finalisierung wirksam.
Getestet: UTC-Datumsvalidierung einschließlich Schaltjahren, mehrere Eingaben,
fehlende Zeitstempel, HTML-Escaping, wiederholtes Ersetzen und unveränderte
benutzerdefinierte Vorlagen. Die vollständigen 114 Rust-Tests bestanden.
