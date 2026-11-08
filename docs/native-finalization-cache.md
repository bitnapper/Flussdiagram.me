# Finalisierung bei vollständig gültigen globalen Caches

Nach der Modellverarbeitung prüft die isolierte Finalisierung bereits den
Checkpoint, die PBF-/Runtime-Signatur und alle erfolgreichen Flussartefakte.
Bei inkrementellen Aufträgen mit aktivierten Stillgewässern und Veröffentlichung
prüft sie anschließend die vorhandenen globalen Snapshots, bevor sie den PBF
erneut importiert.

Nur wenn **beide** Snapshots gültig sind, entfällt dieser zweite PBF-Import.
Dabei gelten dieselben Signaturen, Dateityp-, Dateilisten-, Byteanzahl- und
SHA256-Prüfungen wie bei ihrer bisherigen Wiederverwendung nach dem Import.
Die Website-Ressourcen werden ebenfalls in die bestehende Signatur eingebunden.
Die Prüfung berücksichtigt die getrennte Zuständigkeit des GKZ-Imports für
`site/catchments/` und `site/catchments-*`; native Dateien wie `catchments.js`
bleiben Bestandteil des Website-Snapshots.

Der gültige Modellcheckpoint bindet die vollständigen Quelldatei-Inhalte und
die Runtime. Im Cachefall werden dessen Datensatzzähler nicht durch erneutes
Parsen bestätigt; die unveränderte Eingabe ist durch die Signatur gebunden.
Die Snapshot-Wiederverwendung vertraut weiterhin weder Dateizeiten noch
allein der Dateigröße.

Bei einem globalen Cache-Fehltreffer bleibt der bisherige Import-/Reparaturpfad
aktiv. Ein veränderter oder ungültiger Checkpoint bzw. ein beschädigtes
Flussartefakt bleibt dagegen ein Fehler vor der Snapshot-Wiederverwendung.
Bei partiellen Snapshot-Treffern kann die Dateiprüfung im normalen Pfad erneut
anfallen. Nicht-inkrementelle Aufträge und Aufträge mit nur einem der beiden
globalen Ausgabetypen verwenden weiterhin den bisherigen Ablauf.

## Erwartetes Ergebnis im warmen Messlauf

Im Erfolgsfall erscheint:

```text
Rust: finalization snapshots reused; PBF import skipped
```

Der Abschlussbericht enthält `finalization_import_seconds: 0.0`; Stillgewässer
und Veröffentlichung erhalten jeweils `cache_status: reused`. Die Ergebnisdatei
wird wie bisher atomar geschrieben und bleibt an den unveränderten
Modellcheckpoint gebunden. Der überwachende Prozess übernimmt sie auf demselben
Weg wie im Importfall; die Aufteilung der Prozesslebenszeiten bleibt bestehen.

Im bisherigen DACH-Messlauf kostete allein dieser Import 40,06 Sekunden.
Sein Wegfall ist das konkrete Ziel; ein entsprechender Gesamtlaufzeitgewinn
ist damit noch nicht gemessen. Der schnelle Wiederverwendungspfad für den
**gesamten** unveränderten Build importierte schon vorher keinen PBF und wird
durch diese Änderung nicht beschleunigt.

Die Cache-Schemata und die Berechnung der Snapshot-Signaturen bleiben gleich.
Ein neu gebauter Worker invalidiert durch die bestehende Binärbindung dennoch
die bisherigen Cacheidentitäten. Für einen späteren DACH-Vergleich werden
zuerst Caches mit diesem Worker aufgebaut und danach derselbe Worker mit
unveränderten Eingaben erneut gemessen.
