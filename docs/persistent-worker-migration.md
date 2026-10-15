# Persistenter nativer Worker und PBF-Handles

`--serve [BYTE_LIMIT]` verarbeitet aufeinanderfolgende NDJSON-Anfragen im selben Rust-Prozess. Bestehende Einzelaufrufe behalten ihr Eingabeformat und verwenden denselben Request-Decoder. Der Prozess schreibt ausschließlich versionierte Antworten nach stdout; Diagnoseausgaben bleiben auf stderr.

Jeder Frame enthält `schema_version=1`, eine strikt steigende positive `id` und eine `operation`. `call` ruft einen bestehenden nativen Modus auf, `put/get/drop` halten explizit benannte JSON-Werte und `stats/shutdown` steuern die Sitzung. `bindings` setzen Werte beziehungsweise JSON-Pointer aus gehaltenen Ergebnissen in vorhandene Zielpositionen der nächsten Anfrage ein. `save_as` und `return_result=false` behalten Ergebnisse, ohne sie vollständig an Python zurückzusenden. Unbekannte Felder werden auch bei Status-/Shutdown-Anfragen abgelehnt.

`import_pbf` importiert gefilterte PBFs direkt in einen gehaltenen nativen Datensatz. Python übergibt Pfade, osmium-/Filterkonfiguration und die bisherige Unicode-Konfiguration; zurück kommen Handle, Objektzahlen und Speicherabschätzung. `dataset_graph` berechnet beliebig viele Flussgraphen aus diesem Datensatz. Weder der vollständige OSM-Datensatz noch eine große Datensatz-JSON-Datei verlassen dafür den Worker. Ergebnisgraphen können ebenfalls intern unter Handles bleiben.

`RustWorkerSession` besitzt eine Sitzung pro aufrufendem Prozess. Anfragen werden geordnet, Antwort-ID und -Schema geprüft und Ausgabemengen begrenzt. Timeout, Abbruch, defekte Antworten und Prozessfehler beenden die gesamte Worker-Prozessgruppe einschließlich osmium-Kindern. Es gibt weder automatisches Wiederholen noch stillen Python-Fallback. Normale fachliche Anfragefehler lassen die Sitzung und unbetroffene Handles bestehen. Eine geerbte Sitzung wird nach fork vor dem Zugriff auf ihre Sperre abgelehnt.

Explizite native Modell-/Compare-Aufrufe in `pipeline.process` und regionalen Einzelgewässer-Aufträgen teilen jetzt eine Sitzung für Modellberechnung und Render-/Exportaufrufe. Der Standard Python bleibt unverändert. Worker entstehen innerhalb des jeweiligen Regionalprozesses, nicht vor dessen fork. Die bisherigen Backend-/Binary-Fingerprints bleiben erhalten.

## Ressourcen und Grenzen

Das Budget beträgt standardmäßig 256 MiB. JSON-Werte zählen mit ihrer serialisierten UTF-8-Größe; native Datensätze zählen mit einer ausdrücklich geschätzten Struktur-/Stringkapazität. Ersetzen oder Löschen aktualisiert die Zähler. Ein abgewiesenes Ergebnis ersetzt keinen alten Eintrag. Das Budget ist **keine harte Prozess-RSS-Grenze**; der PBF-Import wird zunächst aufgebaut und danach gegen das Haltebudget geprüft. Maximalgrößen für Anfrage-/Antwortframes und zeitlicher Prozessabbruch gelten separat.

Die bestehende Modellpipeline paketiert ihre fachlichen Einzelschritte weiterhin in Python. Der gehaltene PBF-/Graph-Pfad ist ein zusätzlich geprüfter Baustein, noch keine vollständig native Gesamtmodell-Orchestrierung. Diese weitere Komposition, Regionalfinalisierung und große PBF-/RAM-Abnahme stehen aus.

## Prüfung

Die Implementierung besteht 80 gezielte Worker-/Pipelinefälle: vollständige Artefaktparität, genau ein Worker je Modelllauf, echte kleine PBFs, wiederholte Graphberechnung, Handles, Limits, Protokollfehler/Erholung, nebenläufige Aufrufer, fork-Schutz und Timeout mit Kindprozess. Mit frischem Release-Worker und osmium bestehen alle **8.762 Tests**. Außerdem bestehen 32 Rust-Tests, rustfmt, Clippy mit `-D warnings` und der separate installierte Wheel-Smoketest. Der maschinenlesbare Nachweis steht in `migration-proofs/persistent-worker-reference-20261015.json`.
