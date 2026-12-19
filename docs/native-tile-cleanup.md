# Temporäre Kachelverzeichnisse untersuchen

Die Folgeuntersuchung zu #449 bestätigt einen sporadischen Effekt im
Arbeitsverzeichnis dieser Ausführungsumgebung. Das betrifft auch den Worker
vor #449. Direkt nach der Veröffentlichung sind manche temporären Verzeichnisse
weg; bei späteren Prüfungen erscheinen sie wieder. Ein Mitschnitt der
`mkdir`-/`rmdir`-Aufrufe zeigt erfolgreiche Entfernung der beobachteten
Verzeichnisse und danach keinen erneuten `mkdir`-Aufruf der beteiligten
Anwendung für dieselben Pfade. Dies ist kein vollständiger Systemaufruf-Trace.

Derselbe Kachelschreiber mit denselben Eingaben hinterlässt unter `/tmp`
in drei aufeinanderfolgenden Aufrufen keine Reste. Auch ein vollständiger
Niedersachsen-Build unter `/tmp` mit zwei Jobs und Elbe/Oker/Mühlengraben
endet sauber: 62,29 Sekunden, drei neu gerenderte Diagramme, keine Renderfehler,
Wiederverwendung oder Speicherschutzabbrüche. Alle 475 veröffentlichten Dateien
sind bytegleich mit der Referenz aus #449. Auch die fachlichen Berichtsfelder
stimmen überein.

Das spricht für einen orts- oder zeitabhängigen Effekt der Ausführungsumgebung.
Die genaue Ursache ist nicht bewiesen. Insbesondere ist damit kein Fehler der
Python-Standardbibliothek, des Betriebssystems oder eines bestimmten
Dateisystems nachgewiesen. Ein Eingriff in den produktiven Kachelschreiber
ist durch diese Befunde nicht begründet. Rust-Worker und produktiver
Publikationspfad werden in diesem Schritt nicht geändert.

## Reproduzierbare Diagnose und Fehlerfeedback

Das Werkzeug verwendet einen vorhandenen Katalog und dessen Manifest. Es
schreibt pro Ausgabeort drei frische Kachelsätze, prüft alle bisherigen
Ausgaben nach jedem Aufruf und nach dem Worker-Ende und hält die Beobachtungen
in einem JSON-Bericht fest. Bestehende Builddaten dienen als Eingabe.
Die neuen Diagnoseverzeichnisse bleiben für spätere Untersuchungen erhalten.

Im Projektverzeichnis, nach Installation der Python-Abhängigkeiten:

```sh
python scripts/check-native-tile-cleanup.py run \
  --catalogue dist-harz/catalogue.geojson \
  --manifest dist-harz/manifest.json \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --output-root . \
  --output-root /tmp \
  --report tile-cleanup.json
```

`--output-root` kann mehrfach angegeben werden. Hier werden das aktuelle
Dateisystem und `/tmp` verglichen. Für einen anderen Build die beiden
Eingabepfade entsprechend ersetzen. Der Worker aus #449 kann weiterverwendet
werden; für dieses Diagnosewerkzeug ist kein neuer Rust-Build erforderlich.
Ein vorhandener Bericht wird durch `run` nicht überschrieben.

Eine spätere Prüfung derselben Ausgaben ergänzt denselben Bericht:

```sh
python scripts/check-native-tile-cleanup.py inspect --report tile-cleanup.json
```

Die spätere Prüfung startet keinen Worker. Damit lassen sich auch Reste
festhalten, die erst nach dem ursprünglichen Prozessende sichtbar werden.
Bei erneutem Schreiben in frische Diagnoseverzeichnisse einen neuen
Berichtsnamen verwenden. Die Prüfung selbst kann das Timing beeinflussen;
saubere Einzelläufe schließen einen sporadischen Effekt nicht aus.

| Rückgabecode | Bedeutung |
| --- | --- |
| 0 | Bisher weder temporäre Reste noch Änderungen an den Kachelausgaben beobachtet |
| 1 | Temporäre Pfade oder Abweichungen von der ersten Kachelausgabe beobachtet |
| 2 | Eingabe-, Worker- oder Dateizugriffsfehler; Fehlermeldung im Bericht, soweit dieser geschrieben werden konnte |

Der Bericht enthält Eingabe- und Worker-Hashes, Pfade der Diagnoseverzeichnisse,
Prüfzeitpunkte im Ablauf, Dateihashes und Angaben dazu, ob temporäre Kopien mit
den veröffentlichten Kacheln übereinstimmen. Ein einmal aufgezeichneter Befund
bleibt im Bericht erhalten, auch wenn spätere Prüfungen sauber sind.
Die Referenz ist der erste erfolgreiche native Kachelsatz desselben Laufs;
der Diagnosevergleich ersetzt keine Prüfung gegen eine Python-Referenz oder
aller übrigen Builddateien.

Für eine Fehlermeldung den Bericht, den verwendeten Aufruf und die betroffene
Build-/PR-Version weitergeben. Nach einer spät beobachteten Auffälligkeit
zuerst `inspect` ausführen, damit sie im Bericht enthalten ist.

## Nachweis und Grenzen

41 gezielte Python-Tests bestehen: die bisherigen Kacheltests sowie zehn
Testfälle für saubere Abläufe, spät auftauchende identische und abweichende Kopien,
das Worker-Ende,
veränderte veröffentlichte Dateien, Workerfehler und Schutz vorhandener
und beschädigter Berichte. Sechs echte Kachelaufrufe des neuen Diagnosewerkzeugs über beide
Ausgabeorte bleiben inklusive späterer Prüfung sauber. Ältere, weniger stark
instrumentierte Wiederholungen zeigen den Effekt im Arbeitsverzeichnis.

Der vollständige Kontrollbuild ist ein Korrektheits-/Bereinigungstest und
kein neuer Performancevergleich. Es gibt weiterhin keine allgemeine
Garantie für rückstandsfreie Bereinigung in der betroffenen Umgebung und
keinen Nachweis eines Problems auf dem Rechner des Nutzers.

Rohdaten, Quellen der Diagnoseinstrumentierung und Hashes stehen im
[Nachweis](migration-proofs/niedersachsen-native-tile-cleanup-20261017.json).
