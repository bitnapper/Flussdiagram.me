# Cache und Wiederaufnahme im direkten Rust-Build

Der Schema-127-Auftrag `--build-rivers` unterstützt das optionale Feld
`incremental` (Standard `false`). Der Plan-Helfer setzt es mit `--incremental`.
Ohne dieses Feld bleibt der bisherige Vertrag eines neuen Ausgabeordners gültig.
Die Cacheprüfung und Wiederaufnahme laufen vollständig in Rust.

## Verwendung und Besitz

Ein erster Lauf erzeugt die drei Gewässerdateien und einen Cachezustand je
erfolgreichem Gewässer. Für spätere Läufe wird derselbe Plan mit
`incremental: true` verwendet. Die Liste der IDs darf geändert werden; bereits
vorhandene, nicht angeforderte Gewässer bleiben erhalten. Der Bericht bezieht
sich ausschließlich auf die angeforderten IDs.

Bestehende Ordner werden nur mit dem nativen Besitzmarker `.native-build.json`
übernommen. Regionale Python-Ausgaben und frühere native Ausgaben ohne diesen
Marker werden nicht automatisch adoptiert. Ein erster Build in einem neuen
Ordner legt ihn an. Die Formate `.native-build-state.json` und `.render-state.json`
sind getrennte Verträge und werden nicht gegeneinander ausgetauscht.

Eine nicht blockierende Betriebssystem-Dateisperre auf `.native-build.lock`
verhindert gleichzeitige Veränderungen desselben Ausgabeordners. Die Sperre
wird beim Prozessende auch nach einem Abbruch vom Betriebssystem freigegeben;
die Lockdatei darf bestehen bleiben. Fremde Ausgabeordner werden nicht verändert.
Symlinks als Ausgabeordner, Gewässerverzeichnis oder Besitz-/Sperrdatei werden
nicht als reguläre Build-Verzeichnisse übernommen.

## Wann wird wiederverwendet?

Die Inhaltsbindung umfasst geordnete SHA-256 der PBF-Dateien, Filter und Unicode-
Normalisierung, die tatsächliche Modellkonfiguration einschließlich nativer
Way-Verknüpfungen, SVG-Optionen/CSS, das Rust-Binary, das osmium-Kommando und die
gewählten GEOS-/PROJ-Dateien einschließlich ihrer Bibliotheksbegleiter. Auch die
optionale [Gebietszuordnung](native-river-areas.md) ist Teil der Inhaltsbindung;
geprüft wird die endgültige angereicherte Datei.

Die PBF-Bindung ist zunächst konservativ: Jede inhaltliche PBF-Änderung macht
alle angeforderten Gewässer ungültig. Sie ist kein selektiver Objektfingerprint
wie im regionalen Python-Cache. Dateiname und mtime sind dagegen keine
Inhaltsidentität. Reihenfolge der Eingaben bleibt wegen der Importregeln relevant.
Workerzahl, Batchgröße und Retained-Grenze erzwingen allein keine Neuberechnung.
Die ID-Auswahl begrenzt die Way-Verknüpfungen auf angeforderte, nicht durch eine
aktive Review-Entscheidung zurückgestellte Ziele. Ändert sich dadurch die
Linktabelle, werden angeforderte Checkpoints konservativ neu berechnet; sonst
könnten JSON und SVG Links auf nicht veröffentlichte Diagramme behalten.
Nicht angeforderte private Checkpoints bleiben erhalten. Eine unveränderte
Auswahl oder eine Änderung ausschließlich nicht vorhandener IDs kann weiterhin
Treffer liefern.

Jeder Zustand bindet Gewässer-ID, erfolgreichen Ergebnisdatensatz, QA und Fakten
sowie die exakt drei Ausgabedateien. Ihre tatsächlichen Größen und SHA-256 werden
vor einem Treffer erneut geprüft; aktuelle Dateigrenzen gelten auch für Treffer.
Beschädigte, fehlende, fremde oder nicht lesbare Zustände/Dateien ergeben einen
Fehltreffer. Symlinks auf Cache-/Artefaktdateien ergeben ebenfalls keinen Treffer.

Treffer überspringen Modellbatches und Veröffentlichung. Ihre QA und Fakten
bleiben erhalten, `phase_seconds` ist leer; alte Rechenzeiten werden nicht als
aktuelle Phasen gemeldet. Der aktuelle Bericht enthält `cache.reused`,
`cache.rebuilt` und je Gewässer `cache_status`/`cache_check_seconds`.
PBF-Import, Index/Way-Verknüpfungen, Structural QA und Inhaltsprüfungen werden
weiterhin ausgeführt. Ein warmer Lauf bedeutet deshalb nicht null Arbeit.

## Veröffentlichung und Abbruch

Ein Gewässer wird zuerst vollständig in einem eigenen Stagingbereich gebaut.
Nach Größen-/Hashprüfung wird sein Zustand dort geschrieben. Ein Verzeichnis-
austausch veröffentlicht Dateien und Zustand gemeinsam. Bei einem Ersatz liegt
das bisherige Verzeichnis vorübergehend unter `.native-build-backups/ID`.

Beim nächsten Start unter gehaltener Sperre wird ein solcher Austausch repariert:
Fehlt das Zielverzeichnis, wird die vorherige Version zurückgeschoben. Ist die
neue Version bereits installiert, wird das Backup entfernt. Verbliebene native
Staging- und temporäre Berichtsdateien werden danach bereinigt.

Erfolgreiche Gewässer sind sofort wiederaufnehmbare Checkpoints; sie warten nicht
auf den letzten Auftrag. Ein kompakter atomar ersetzter Zwischenbericht mit
`completed: false` zeigt den Fortschritt. Der vollständige Bericht mit
`completed: true` wird erst nach Abschluss aller Aufträge geschrieben. Die
Zustände der Gewässer sind die Grundlage der Wiederaufnahme, nicht ein eventuell
fehlender oder unterbrochener Bericht.

Scheitert ein Ersatz, bleiben bisherige Dateien erhalten; der aktuelle Auftrag
meldet einen Fehler und keinen Cachetreffer. Es gibt keinen stillen Rückfall auf
alte Ergebnisse für geänderte Eingaben. Beim nächsten Versuch werden die
aktuellen Inhalte und Optionen erneut geprüft. Bereits bestätigte Ausgaben
bleiben auch bei einem späteren fatalen Fehler erhalten. Ein neuer Ordner ohne
bestätigtes Gewässer wird bei behandelten fatalen Fehlern entfernt.

Die Sperre und Wiederherstellung sind für Prozessabbrüche ausgelegt; eine
Transaktion des gesamten regionalen Webbestands ist damit nicht verbunden.
Der optionale [Wasserflächen-Snapshot](native-river-waterbodies.md) besitzt einen
eigenen Cache auf Basis der erfolgreichen Gewässerdateien. Der optionale
[globale Daten-Snapshot](native-global-publication.md) bindet Manifest,
Gesamtkatalog, Browserindex und Kacheln an dieselbe aktuelle Auswahl.
Die optionale [Website-Finalisierung](native-website-finalization.md) integriert
HTML/SEO, Objektindex und Webressourcen in denselben Snapshot. Das installierbare
native Standardprofil und die abschließende regionale Integration bleiben offen.

## Abnahme

Die Implementierung wurde mit 12.415 Python-Tests, 91 Rust-Tests, Rustfmt,
Clippy (`-D warnings`) und dem installierten Wheel-Smoke-Test geprüft.
248 gezielte Python-Tests decken den nativen Build, Cache und die gemeinsame
Quellklassifikation ab; sie sind in der Gesamtsuite enthalten. Die Plan-Ausgabe
kopiert gemeinsame Unicode-/Regelobjekte, sodass Änderungen an einem Plan keine
späteren Aufträge beeinflussen.

Die reale Abnahme verwendet denselben fixierten Niedersachsen-PBF und dieselben
32 Gewässer wie die vorherige direkte Build-Abnahme:

| Lauf | Wiederverwendet | Neu berechnet | Ergebnis |
| --- | ---: | ---: | --- |
| Prozessabbruch mit SIGKILL | – | 1 bestätigter Checkpoint | Wiederaufnahme möglich |
| Wiederaufnahme | 1 | 31 | 32 erfolgreich |
| Vollständiger Trefferlauf | 32 | 0 | Kein Modellbatch |
| Reparatur einer beschädigten SVG | 31 | 1 | Ursprüngliche Dateien wiederhergestellt |

Alle abgeschlossenen Läufe liefern dieselben 96 Kerndateien bytegenau und
dieselben 390 QA-Befunde (383 Modell-, 7 Structural-QA-Befunde). Die Retained-
Zähler sind jeweils null. 475 Quell-/Testdateien wurden vor und nach jeder Phase
gegen den Implementierungsstand geprüft. Python-Aufrufe waren im nativen
Prozess durch fehlschlagende Kommandowächter abgesichert.

Der Trefferlauf dauerte in dieser funktionalen Einzelbeobachtung 14,16 Sekunden.
Daraus folgt kein kontrollierter Gesamtregions- oder RSS-Vergleich.

Die [Testnachweise](migration-proofs/native-river-cache-validation-20261020.json),
[Originalpläne und Berichte](migration-proofs/native-river-cache-20261020.json)
und das [ausgeführte Abnahmeskript](migration-proofs/native-river-cache-20261020.py)
sind archiviert. Das Skript dokumentiert die damaligen absoluten Laufzeitpfade;
PBF, Werkzeugdateien und lokale Hilfsdateien sind keine Repository-Artefakte.
