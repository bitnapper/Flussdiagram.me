# Rust-Modus im regionalen Standardaufruf

Die [operativen Einstiegspunkte](native-operational-build.md) beschreiben die
Konfiguration für `make build`, `make incremental` und den öffentlichen Upload
sowie den separaten Python-Catchment-Schritt.

`riverfahrplan-regional-build` verwendet standardmäßig Rust und verbindet den bestehenden
CLI-Einstieg mit dem zusammenhängenden Rust-Build. Python übersetzt Optionen
und liest den Abschlussbericht; PBF-Import, Auswahl, Index, Fingerprints,
Review-State, Modelle und vollständige Website-Veröffentlichung laufen in Rust.
Der installierte Einstieg verwendet `regional_cli.main`. Parser und gemeinsame
Optionswerte liegen unabhängig vom alten Build in `regional_cli.py` und
`build_options.py`; die Host-/cgroup-RAM-Erkennung liegt in `system_memory.py`.
Der Rust-Modus importiert weder `regional.py` noch Python-Graph, Hydrologie,
Pipeline, Renderer, NetworkX, Shapely oder PyProj. Sein CLI-Adapter benötigt nur
die Python-Standardbibliothek und startet den vorhandenen nativen Worker.

Nach Übernahme der neuen Konsolen-Zuordnung die bestehende Installation einmal
aktualisieren (in derselben virtuellen Umgebung wie bisher):

```sh
python -m pip install -e .
```

Ein Rust-Neubau ist nicht erforderlich; native Gewässer-Checkpoints bleiben
gültig. Als Moduleinstieg steht auch `python -m riverfahrplan.regional_cli` bereit.
`regional.main`, `regional.make_parser` und die bisherigen privaten RAM-/Jobs-
Hilfsnamen bleiben als Kompatibilitätsimporte erhalten. Ein ausdrücklicher Import
des alten Moduls lädt weiterhin dessen Abhängigkeiten.

Erst `--build-engine python` lädt den bisherigen Regional-Build. Seine
Verarbeitung und Optionen bleiben erhalten. Die Python-Algorithmen und die
gemeinsamen Paketabhängigkeiten werden in diesem Schritt nicht entfernt:
Referenzpfade und geeignete Helfer verwenden sie weiterhin. Die Entkopplung ist
kein Nachweis einer zusätzlichen Beschleunigung des eigentlichen Rust-Builds.

```sh
riverfahrplan-regional-build --build-engine rust \
  --rust-command /absolute/prefix/bin/riverfahrplan-catalogue-geometry \
  --runtime-config /absolute/runtime.json \
  --pbf-input /absolute/region.osm.pbf --osmium-command /absolute/osmium \
  --output /absolute/dist-region --region-bbox 9.8,51.5,11.2,52.2 \
  --layout-preset metro --jobs auto
```

Installation und Hostkonfiguration: [nativer Einstieg](native-runtime-profile.md).
Der öffentliche Ordner ist **`dist-region/site/`**. Der übergeordnete Ordner
enthält native Checkpoints und den Build-Report und wird nicht als Website
ausgeliefert. `--build-engine python` wählt den Python-Referenz-/Fallbackpfad
ausdrücklich. Für `scripts/build.sh`, Make und Upload ist `BUILD_ENGINE=rust` ebenfalls
Standard; `BUILD_ENGINE=python` erhält den bisherigen Python-Betrieb. Fehlende
native Laufzeitoptionen führen zu einem Fehler, nicht zu einem stillen Fallback.

Mehrere PBFs und `--wikidata-id` mit Q-, R- oder W-Kennungen sind wie bisher möglich.
Explizite IDs überstimmen die automatische Zielauswahl; eine zusätzlich
angegebene Box begrenzt dann ausschließlich den Fließgewässerkatalog.
Ohne IDs wird die [native regionale Auswahl](native-regional-selection.md)
verwendet. Gebietsdaten, verbundene Stillgewässer und vollständige Website
sind im regionalen Rust-Modus eingeschaltet. `--web-assets` wählt einen eigenen
Ressourcenbestand; Standard sind die installierten Paketressourcen.
`--site-url`, Layout, Vertikalskalierung und `--incremental` werden übernommen.
`--native-model-batch-size 0` verwendet hier den nativen Standard von vier
Modellen; 1–1024 wählt ein explizites Batch-Limit. Das CLI-Speicherbudget
`--native-cache-mib` verwendet standardmäßig `auto`: verfügbarer RAM abzüglich
25 % Reserve, mindestens jedoch 1024 MiB Reserve. Linux verwendet `MemAvailable`
und erkennbare cgroup-Grenzen; freier RAM ist nur ein Fallback, Swap zählt nicht.
Bei 22 GiB verfügbarem RAM ergibt das 16896 MiB Budget und 5632 MiB Reserve.
Eine positive MiB-Zahl überschreibt die Automatik. Ohne ermittelbaren RAM oder
bei zu wenig verbleibendem RAM verlangt der CLI eine explizite Einstellung bzw.
mehr verfügbaren RAM. Der Start protokolliert das gewählte Budget.

Das Budget begrenzt die geschätzten gehaltenen Daten gemeinsam, nicht den RSS
des Gesamtprozesses. Temporäre Importdaten und Modellberechnungen benötigen
zusätzlich Speicher. `retained dataset byte estimate limit exceeded` meldet die
interne Schätzgrenze, keinen nachgewiesenen Betriebssystem-Speichermangel.
Die Automatik ersetzt die für DACH zu kleine feste 2048-MiB-Vorgabe; ein vollständiger
DACH-Build auf einem 30-GiB-Rechner ist damit noch nicht abgenommen.
Im Python-Steuerungspfad bedeutet `auto` weiterhin 2048 MiB je nativem Worker.
Der direkte Rust-Binary-Aufruf behält seine numerische Vorgabe von 6144 MiB;
die hier beschriebene Automatik gehört zum regionalen CLI und Make.

Ein leerer, nach Cleanup verbliebener Ausgabeordner wird vor einem frischen
Aufruf entfernt. Befüllte Ordner werden dabei nicht gelöscht oder übernommen;
native Wiederverwendung erfordert `--incremental` und einen nativen Besitzstand.
Python-Rendercaches sind keine nativen Checkpoints.

Zusatzoptionen für `--resume`, Standalone-Zweitausgaben, benutzerdefinierte
Stylesheets, einzelne Backend-Mischer, Worker-Reuse und Catchment-Import werden
vor dem Build abgewiesen. Sie werden nicht still ignoriert. Netzwerk-/Catchment-
Werkzeuge bleiben separate Python-Werkzeuge. `--fail-on-render-error` behält die
bisherige CLI-Semantik: abgeschlossene Builds mit einzelnen Renderfehlern
ergeben nur mit dieser Option einen Fehlerstatus; fatale native Fehler sind
immer Fehler. Der direkte Rust-Aufruf verwendet weiterhin seinen Exit-2-Vertrag.

## Review-State

Standard ist dieselbe externe Datei wie bisher:
`dist-region-review-state.json` neben dem Ausgabeordner. `--review-state` kann
einen anderen expliziten Pfad wählen. Die Datei muss außerhalb des nativen
Ausgabeordners liegen; Symlinks werden abgewiesen. Native Schreiber sperren eine
benachbarte `.lock`-Datei. Python- und Rust-Builds dürfen denselben Prüfstand
nicht gleichzeitig schreiben; die bisherige Python-Klasse verwendet diese
native Sperre nicht.

Die bestehenden Entscheidungen aus `build_deferrals.DEFERRALS` werden durch
den Entwicklungs-Exporter in das native Profil aufgenommen. Im regionalen
Rust-Modus sind sie aktiv. Der direkte native Einstieg aktiviert sie explizit
mit `--review-state DATEI`. Ohne diese Option bleibt sein bisheriger Vertrag
erhalten. Schema-127-Pläne können ein optionales `review`-Objekt mit
`state_path` und einer `decisions`-Map aus Kategorie und Begründung tragen.

Der Datenfingerprint ist identisch zu `DatasetFingerprints.signature` auf dem
indizierten Teildatensatz mit leeren Links und `{"review_schema":1}`.
Bestehende Schema-1-Baselines werden unverändert gelesen. Eine erste Baseline
wird atomar gespeichert, bevor der Build fortfährt. Eine Datenänderung ergibt
`review_required` und überschreibt die bestätigte Baseline nicht. Unveränderte
Daten ergeben `deferred`. Beide Fälle überspringen die Modellberechnung und
werden nicht als Renderfehler gezählt. Der externe Prüfstand überlebt Cleanup.
Bericht, Status, Begründungen und Review-Felder bleiben zu Python kompatibel;
die native Zeile ergänzt `river_id`. Der native Abschlussbericht enthält die
bisherigen `*_rivers`-Zusammenfassungsfelder für Benachrichtigungen.

## Automatische Parallelität

Native `--jobs auto` reserviert rechnerisch einen CPU-Kern und 1024 MiB
verfügbaren RAM, schätzt 512 MiB je Modellthread und begrenzt auf vier Threads
sowie die Zahl ausgewählter Aufgaben. Mindestens ein Thread bleibt erlaubt.
Rusts `available_parallelism` berücksichtigt die für den Prozess verfügbare
Parallelität; dieser Wert kann vom alten `os.cpu_count()` abweichen.
Unter Linux werden `MemAvailable` und cgroup-v1/v2-Grenzen berücksichtigt.
Ohne ermittelbaren RAM gelten CPU-, Aufgaben- und Vier-Thread-Grenze.
Dies ist eine Schätzung und keine RSS-Begrenzung oder Messung des Gesamtspeichers.

`--jobs 1..32` wählt explizite Threads, begrenzt durch die Zahl der Aufgaben.
Der Report enthält `workers` und `job_limits` mit den Auswahlgründen.
Im direkten nativen Aufruf ist `--jobs` alternativ zu `--workers` möglich.
Ohne `--jobs` bleibt dessen bisheriger Standard unverändert.
`--publication-bbox` ergänzt dort den Katalogfilter für explizite IDs.

Der native Bericht enthält native Stufenzeiten; die bisherigen Python-
`build-metrics.json`-Dateien werden in diesem Modus nicht erzeugt. Vollständige
regionale Betriebsabnahme, Umschaltung der operativen Standardkonfiguration und
kontrollierter Gesamtzeit-/Speichervergleich bleiben anschließende Arbeit.

## Abnahme vom 21. Oktober 2026

Der Produktions-/Teststand `d12e1ac2301491e200ba59a652d97a1605296589` besteht
12.837 Python-Tests und 92 Rust-Tests, einschließlich 337 gezielter Tests
mit 35 neuen CLI-/Review-Fällen. Geprüft sind bestehende und neue Baselines,
geänderte Geometrien, Cleanup, ungültige und gesperrte Zustände, fehlende
Python-PBF-/Modellaufrufe, Fehlerstatus und Jobs-/Katalogfilter-Verträge.
Die Rust-Tests prüfen die Scheduling-Grenzen auch mit unbekanntem RAM und
kleinen CPU-/Aufgabenzahlen. rustfmt, Clippy und Release-Build sind bestanden.

Der [Validierungsnachweis](migration-proofs/native-regional-cli-validation-20261021.json)
enthält Logs, Versionen und 497 Quell-/Test-Blobs. Nach der vollständigen Suite
wurden ausschließlich der Referenzadapter im Abnahmescript und die Wheel-
Paketliste korrigiert; Produktionscode und Tests blieben unverändert. Der
erneute Wheel-Smoke-Test und die vollständige reale Abnahme prüfen diesen
endgültigen Paketierungsstand. `icons/README.md` und `.well-known/security.txt`
sind jetzt auch im installierten Ressourcenbestand enthalten.

Die [reale Abnahme](migration-proofs/native-regional-cli-20261021.json)
verwendet den Stand `6688d33e3b3bcfd72ed1f2c18c1969c4af44de19`, ein
nicht-editierbar installiertes Wheel und das separat installierte Rust-Binary.
Der fixierte Niedersachsen-PBF enthält 508.022.013 Bytes. Die 27 bisherigen
Q-/R-/W-Diagramme werden um den expliziten Review-Fall Kleine Schweimke
(`Q258109`) ergänzt, insgesamt also 28 angeforderte Gewässer.

Der Python-Fingerprint wird unabhängig über den nativen Export ausschließlich
dieses Review-Teildatensatzes berechnet und als bestehende Python-Baseline
gespeichert. Der produktive Build verwendet diesen Export nicht. Die native
Review-Prüfung liefert denselben SHA-256, erhält die Baseline und überspringt
die Modellberechnung für das zurückgestellte Gewässer. Eine anschließend
abweichend gesetzte bestätigte Baseline ergibt dauerhaft `review_required`,
auch nach Löschen des Buildordners und neuem Aufbau. Die synthetischen Tests
prüfen zusätzlich tatsächliche Geometrieänderungen für beide bekannten Fälle.

| Lauf | CLI-Prozesszeit | Cache-Treffer | Öffentliche Dateien |
| --- | ---: | ---: | ---: |
| Neuaufbau mit bestehender Python-Baseline | 27,414 s | 0 | 494 bytegleich |
| Inkrementeller Lauf | 13,131 s | 27 | 494 bytegleich |
| Abweichende bestätigte Baseline | 13,525 s | 27 | 494 bytegleich |
| Reparatur des beschädigten Website-Index | 14,952 s | 27 | 494 bytegleich |
| Neuaufbau nach Cleanup | 26,483 s | 0 | 494 bytegleich |

Alle 27 Diagramme und 24 verbundenen Stillgewässer werden erfolgreich
veröffentlicht. Sämtliche öffentlichen Dateien entsprechen der vorherigen
regionalen Auswahl-Abnahme bytegenau. Die drei inkrementellen Läufe berechnen
keinen Modellbatch. Automatisch werden in diesen Läufen drei Threads anhand
der protokollierten CPU-/RAM-Grenzen gewählt. Alle Retained-Zähler werden
freigegeben; vor und nach jedem Lauf sind PBF, Programme und alle 497 Quell-/
Test-Blobs geprüft. Die aufrufende Python-CLI bleibt der dünne Adapter;
zusätzliche Python-Unterprozesse sind im nativen Ablauf per PATH gesperrt.
Die Zeiten sind einzelne Funktionsläufe, kein allgemeiner Performance-/RSS-
Nachweis. Linux ist geprüft; eine FreeBSD-Betriebsabnahme ist nicht erfolgt.

Reproduktion: `PYTHONPATH=src python scripts/check-native-regional-cli.py --help`.

## Große automatische Auswahlen und laufende Diagnose

Die automatische Katalogauswahl hat keine feste Grenze von 100.000 Gewässern
mehr. Diese zusätzliche Rust-Grenze verhinderte DACH-Builds, obwohl der Import
sein Speicherbudget bereits eingehalten hatte. Die Auswahl wird nicht gekürzt;
Sortierung, Duplikatentfernung, Bounding Box und Ausschlüsse bleiben wirksam.
Die separaten Validierungsgrenzen für explizite Plan-IDs, Ausschlusslisten und
Review-Konfigurationen bleiben bestehen. Modellaufträge laufen weiterhin in
begrenzten Batches; das ist keine Garantie für den gesamten Speicherverbrauch.

Rust meldet Importbeginn und -abschluss mit Objektzahlen, ausgewählte Zielzahl,
Index-/QA-Phasen, Gebietsdatenimport und Fortschritt nach dem ersten, jedem 25.
und dem letzten Batch. Der regionale CLI reicht stderr während des Prozesses
weiter; stdout bleibt der abschließende JSON-Bericht. `--quiet` unterdrückt die
laufenden Meldungen, zeigt bei fatalen Fehlern aber die letzten 200 stderr-Zeilen.
Für diese Änderung muss das Rust-Binary neu gebaut und am konfigurierten
`BUILD_RUST_COMMAND` aktualisiert werden; außerdem den Python-Aufrufer aktualisieren.

Der Regressionstest umfasst 100.002 automatisch ausgewählte Ziele sowie
Duplikate und Ausschlüsse. Das ist kein vollständiger DACH-Build und keine
30-GiB-Speicherabnahme. Die bisherige Meldung
`native selection exceeds 100000 rivers` bezeichnete eine feste Anzahlgrenze,
keinen RAM-Peak oder OOM. Ein höheres `--native-cache-mib` beseitigt diese
Anzahlgrenze in einem alten Binary nicht.

## Speicherreservierung des Gebietsindex

Der Gebietsindex reserviert eine Schätzung der dauerhaft gehaltenen Polygone
und kompakten Metadaten. Die frühere Rechnung aus dem 16-Fachen der gesamten
serialisierten Grenz-Eingabe entfällt: Rohknoten, unbenutzte Tags und Ways sowie
die Eingabecontainer werden nach dem Aufbau freigegeben und sind keine dauerhaft
gehaltenen Indexdaten. Diese Rechnung konnte DACH auch mit rund 21 GiB gemeinsamem
Budget vor dem Polygonaufbau abweisen.

Die neue Schätzung zählt 128 Bytes je beitragender Koordinate, 1024 Bytes je
beitragendem Way, 2048 Bytes je Gebiet und das 16-Fache der kompakten
Metadaten-JSON-Länge, zuzüglich 256 Bytes je Gebiet für den räumlichen Suchindex
und 2 MiB Grundreserve. Mehrfach verwendete Ways
werden je Gebiet erneut gezählt; unvollständige/ungültige Kandidaten können
konservativ mitgezählt werden. Beide Eingänge (PBF und Schema 101) verwenden
dieselbe Rechnung. Geometrieaufbau, Gebietsfilter und Abfragen bleiben gleich.

Das ist eine explizite Schätzregel mit Zuschlägen, keine Messung der GEOS-
Allokationen und keine harte RSS-Grenze. Import und Polygonaufbau benötigen
vorübergehend zusätzlichen Speicher; geometrische Operationen können weitere
Koordinaten erzeugen. Ein erfolgreicher vollständiger DACH-Lauf unter 30 GiB
ist weiterhin erforderlich. Die Budgetprüfung bleibt aktiv und meldet bei
Überschreitung Gesamtbedarf, Fehlbetrag und die einzelnen gehaltenen Komponenten.

## DACH: begrenzte Linkkonfiguration und Prozessmesswerte

Die globale Way-/Gewässer-Zuordnung wird nach Berechnung der vollständigen
Cachekennung aus der JSON-Modellkonfiguration entfernt und einmal als
geordnete ID-/String-Tabelle gehalten. Pro Batch werden nur Einträge für Ways
seiner ausgewählten Teildatensätze als JSON erzeugt. Dadurch kopieren
Batchvalidierung und einzelne Modelle keine vollständige regionale Linkliste
mehr. Auswahl- und Review-Filter der Linkziele bleiben erhalten. Die Auswahl
für diese Eingrenzung liest den Index zusätzlich, materialisiert dabei aber
keine OSM-Datensätze; der Modellrunner behält seine Fehlerbehandlung je Gewässer.

Unter Linux melden die Zwischenstände für den Rust-Prozess `rss`,
`peak_rss` und `swap` in MiB aus `/proc/self/status`. Messpunkte liegen nach
PBF-Import, Regionalindex, Konfigurationsvorbereitung und Gebietsindex sowie
bei den bisherigen Batch-Zwischenständen. `peak_rss` ist der bisherige
Prozesshöchstwert; der aktuelle Swap-Wert ist kein Swap-Höchstwert. Externe
osmium-Prozesse und andere Anwendungen sind in diesen Werten nicht enthalten.
Auf Plattformen ohne diese Angaben wird die Messung als nicht verfügbar gemeldet.

Die Änderung behebt einen im Quellcode nachgewiesenen globalen Kopierpfad.
Sie ist noch kein Nachweis für den gesamten DACH-Speicherbedarf oder dessen
Laufzeit. Die vorherige Abnahme für Niedersachsen darf nicht als DACH-Nachweis
verstanden werden. Bereits erzeugte native Checkpoints sollten erhalten
bleiben; ein neu gebautes Binary kann wegen der gebundenen Programmkennung
aber eine Neuberechnung auslösen. `make build` führt weiterhin Cleanup aus.

## Laufende Phasenmessung für große Builds

Die Abschlussübersicht nennt auch die Cachezähler `areas_rechecked` und
`area_models_updated`, sofern der Worker sie liefert. Eine erneute
Gebietsprüfung kann ohne Änderung des gespeicherten Modells enden; diese
Zähler sind keine zusätzlichen Renderläufe.

Fehler, Zurückstellungen und nötige erneute Reviews werden mit Gewässer-ID,
Name und Begründung ausgegeben, bei Fehlern einschließlich der Phase, sofern
vorhanden. Die Übersicht zeigt höchstens 20 solche Einträge und nennt die
Zahl der übrigen; alle Details bleiben in `build-report.json`. Namen und
Meldungen werden einzeilig und in begrenzter Länge angezeigt. Diese Angaben
erscheinen auch ohne `--stats` und bei `--quiet` in der Abschlussübersicht.
Es wird dafür kein Bericht erneut eingelesen und kein Rust-Neubuild benötigt.

Nach jeder Fortschrittsmeldung folgt `Rust: timing interval ...` mit Zeiten in
Sekunden **seit der vorherigen Timing-Meldung**, beim ersten Mal seit Beginn
der Flussbatches. `wall_seconds` enthält getrennte Messbereiche im Hauptthread:

- `review_cache`: Review-Prüfung und Prüfung vorhandener Checkpoints;
- `batch_preparation`: Auftragsvorbereitung und zusätzliche Auswahl für die Linkkonfiguration;
- `model_batch`: vollständiger Modellbatch einschließlich Auswahl, Modellphasen,
  QA, GeoJSON und vorbereiteter Veröffentlichungsmetadaten;
- `publish_checkpoint`: River-JSON, Gebietszuordnung, SVG, Dateiprüfung und
  Speichern/Übernehmen der Checkpoints;
- `progress_report`: Schreiben der laufenden Berichtssnapshots.

`cache_check_seconds` zerlegt den Bereich `review_cache` zusätzlich in
`review` (Review-Prüfung), `selection` (regionale Gewässerauswahl),
`fingerprint` (Hash der ausgewählten Quelldaten und Links), `checkpoint`
(Verzeichnis-/State-Prüfung, Einlesen und Validieren des Checkpoints) und
`artifacts` (Dateitypen, Byteanzahl und SHA256 der drei Ausgabedateien).
Diese Unterabschnitte sind bereits in `review_cache` enthalten und dürfen
nicht zusätzlich zur Wandzeit addiert werden. Schleifenverwaltung,
Aufräumen der Auswahl und Vorbereitung ausstehender Links liegen ebenfalls
in `review_cache`, aber außerhalb dieser Detailmessungen.
Auch Cache-Fehlversuche zählen; bei einem ungültigen Checkpoint entfällt
die Dateiprüfung. Ohne inkrementellen Cache werden nur Review, Auswahl und
Fingerprint gemessen. Ein vollständiger No-op-Lauf führt diese Schritte
nicht aus und liefert daher keine neue Aufschlüsselung. Für einen gezielten
warmen Messlauf mit unveränderten Eingaben kann ausschließlich die
Wiederverwendung des gesamten Builds übersprungen werden:

```sh
RIVERFAHRPLAN_NATIVE_PROFILE_CACHE=1 make incremental
```

Dieser Schalter lässt den normalen Import-/Index- und Finalisierungspfad
laufen, erhält aber die Cacheprüfung und Wiederverwendung einzelner Flüsse.
Es wird kein Cache gelöscht; Dateitypen, Byteanzahl und SHA256 werden weiterhin
vollständig geprüft. Ohne den Schalter bleibt der schnelle No-op-Pfad aktiv.
Die Profilvariable ändert weder Plan noch per-Fluss-Signaturen.

Die Werte erscheinen in der normalen Abschlussausgabe und mit `--stats`
genau einmal, fehlen bei älteren Berichten und gelten nur für den aktuellen
Lauf. Intervalle setzen nur ihre Detailzähler zurück, nicht die Laufsummen.
Es entstehen fünf feste Aggregatwerte statt neuer Felder pro Gewässer;
Dateien und Fingerprints werden für die Messung nicht erneut gelesen oder
berechnet. Die Änderung erfordert einen Rust-Neubuild. Die vorhandene
Bindung der Cache-Signaturen an die Worker-Binärdatei bleibt bestehen:
Nach Installation einer neuen Binärdatei können deshalb zunächst
Cache-Neuaufbauten anfallen; dieser erste Lauf misst nicht den warmen Cache
der bisherigen Binärdatei. Die Detailmessung selbst ist keine Beschleunigung.

Diese Bereiche sind nicht die gesamte Laufzeit: einmalige Import-/Indexphasen,
Aufräumen, sonstige Verwaltung und die abschließende Website-Veröffentlichung
liegen außerhalb. `job_phase_seconds` summiert die vorhandenen Modellstufen
(`selection`, `start`, `features`, `connections`, `transfers`,
`side_networks`, `branches`, `finalize`, QA und Veröffentlichungsstufen)
sowie die neuen Details `river_json`, `area_enrichment`, `svg` und
`files_and_hashes`. Letzteres umfasst GeoJSON-Verschieben, Hashes und
Veröffentlichungsfakten. Die bestehende Stufe `publication` enthält diese
vier Details bereits, aber noch nicht den Checkpoint-Commit.

**Worker-Summen können sich zeitlich überlappen; sie sind weder CPU-Zeiten noch
zur Batch-Wandzeit zu addieren.** Ebenso dürfen `publication` und ihre Details
nicht zusammengerechnet werden. Bei Fehlern im Veröffentlichungsablauf bleibt
dessen äußere Wandzeit messbar; unvollendete Detailmessungen fehlen.
Cache-Treffer übernehmen keine alten Phasenzeiten in die Summen.

`build-report.json` enthält unter `live_timings` dieselben Kategorien als
kumulative Summen des aktuellen Laufs, schon während der Verarbeitung nach
jedem abgeschlossenen Fluss. Die Schreibzeit des gerade geschriebenen
Snapshots kann erst im folgenden Snapshot enthalten sein. Einzelne
Modellphasen innerhalb eines noch laufenden Batches sind dort noch nicht
sichtbar. Der abschließende Report enthält zusätzlich weiterhin Einzelzeilen.
Die Aggregation hält nur eine feste Zahl von Phasenzählern. Fortschrittszähler
für erfolgreiche/fehlgeschlagene Flüsse werden fortgeschrieben; die bisherigen
zwei vollständigen Durchläufe über alle bisherigen Ergebnisse je Fluss entfallen.

Für eine Diagnose zunächst nach Aktualisierung und Neubau des konfigurierten
Rust-Binary `make incremental ARGS="--native-cache-mib auto --jobs auto"`
starten und die ersten drei bis fünf Fortschritts- und Timing-Meldungen
einschließlich Prozessspeicherwerten prüfen. Ein neues Binary kann bestehende
Cachekennungen ungültig machen. Es ist dafür kein mehrstündiger Vollaufbau nötig.
Die Messung identifiziert Engpässe; sie belegt noch keinen DACH-Performancegewinn.

## Räumliche Vorauswahl für Gebietsabfragen

Der gehaltene Gebietsindex baut einmal einen GEOS-STRtree auf den vorhandenen
Polygonen auf. Flusslinien und Abzweigpunkte fragen zuerst diesen Baum ab.
Nur Kandidaten mit überlappenden Begrenzungsrechtecken gelangen in die
unveränderten exakten GEOS-Operationen. Damit entfallen pro Abfrage der
vollständige Gebietsdurchlauf, wiederholte Rechteckabfragen und Metadatenkopien
für nicht getroffene Gebiete.

Die Linienprüfung verwendet weiterhin Schnitt minus Polygonrand und verlangt
positive Länge. Löcher, reine Berührungen und Grenzverläufe werden daher nicht
als durchflossenes Gebiet gewertet. Punkte behalten die Unterscheidung
`interior`/`boundary`. Kandidaten werden vor der bisherigen stabilen
Ergebnissortierung in Eingabereihenfolge gebracht; auch gleiche Sortierschlüssel
bleiben deterministisch. Indexauflistung und öffentliche Metadaten bleiben gleich.

Baum, Polygone und GEOS-Kontext bleiben im selben bestehenden Gebietsthread.
Die Polygone werden weder dupliziert noch auf zusätzliche Threads verteilt.
Der Baum wird vor den referenzierten Polygonen freigegeben. Das interne
Schätzbudget erhält 256 Bytes Zuschlag je Gebietskandidat für die Baumstruktur;
das ist weiterhin keine gemessene RSS-Obergrenze.

Diese Optimierung betrifft Gebietsabfragen. Der bei großen Flussbatches
beobachtete spätere RAM-/Swap-Anstieg ist damit noch nicht erklärt oder behoben.
Ein DACH-Vergleich muss die neuen `area_enrichment`-Zeiten und den
Prozessspeicher über die früher auffälligen Fortschrittsstände hinaus prüfen.

## Modellbatch-Speicherdiagnose

Mit `RIVERFAHRPLAN_NATIVE_TRACE_MEMORY=1` erzeugt der native Prozess zusätzlich
`Rust: memory trace {...}` auf stderr. Ohne exakt diesen Wert bleibt die
Diagnose aus. Der regionale CLI leitet die Zeilen wie andere Fortschrittsmeldungen
weiter; `--quiet` unterdrückt auch diese Meldungen.

Die Ereignisse nennen Batch-Ziele, Fluss-ID, Thread, Zeit seit dem ersten
Trace-Ereignis und Prozesswerte in **KiB** (`rss_kib`, `peak_rss_kib`,
`swap_kib`). Ohne Linux-Prozesswerte bleibt `process` leer. Alle Speicherwerte
gehören zum **gesamten Rust-Prozess**, nicht zum genannten Modellthread;
parallele Ereignisse dürfen nicht als getrennte Speicherverbräuche addiert
oder einzelne Phasendifferenzen als sicherer Verbrauch dieses Flusses
interpretiert werden.

`subset_materialized` nennt im parallelen Ablauf Knoten-/Way-/Relationszahlen
und die Datensatzschätzung. `wave_materialized` zeigt die gemeinsam
vorbereiteten Datensätze vor dem Start. Die Ereignisse der Modellphasen
(`start`, `features`, `side_networks`, `branches` usw.) zeigen die
jeweils gehaltenen Store-Zähler. Diese zählen serialisierte JSON-Bytes bzw.
geschätzte Datensatz-/Indexbytes, keine vollständigen Heap-Allokationen.
Lokale temporäre Daten innerhalb einer Phase erscheinen dort nicht;
der Prozesshöchstwert kann deren RSS-Peak trotzdem erfassen.

`before_dataset_release` und `after_dataset_release` zeigen die Freigabe
des Eingabeteildatensatzes. `worker_finished` markiert ein gegebenenfalls
gepuffertes Ergebnis, `batch_results_retained` dessen Übernahme in den
übergeordneten Store. `before_model_release`, `after_model_release` und
`batch_cleanup_complete` zeigen Veröffentlichung und Freigabe der Modelle.
Die regionale Quelle und ihre Indizes bleiben zu diesem Zeitpunkt absichtlich
gehalten. Nach Freigabe kann der Allocator Speicher behalten; gleichbleibender
RSS allein beweist deshalb kein noch lebendes Modell oder Speicherleck.

Beispiel nach Neubau des konfigurierten Release-Binary:

```sh
RIVERFAHRPLAN_NATIVE_TRACE_MEMORY=1 make incremental \
  ARGS="--native-cache-mib auto --jobs auto" 2>&1 | tee build-memory-trace.log
```

Beim deutlichen Speicher-/Swap-Anstieg abbrechen und das Log auswerten.
Es enthält viele Detailzeilen; die bisherigen 100-Flüsse-Intervalle reichen
zur Identifikation des auslösenden Auftrags nicht. Die Diagnose verändert
weder Scheduling noch Speicherbudget und ist selbst keine Speicheroptimierung.
Die zusätzliche Protokollierung beeinflusst Laufzeiten; solche Läufe sind
keine unverfälschten Performancebenchmarks.

## Modellthreads über Batchgrenzen hinweg

Der direkte Rust-Build hält seine Modellthreads jetzt bis zum Abschluss der
Flussbatches. Bei vier tatsächlich eingesetzten Workern werden im fehlerfreien
Lauf höchstens vier Threads gestartet, statt vier neue Threads je Batch.
Die Threads erhalten pro Auftrag weiterhin einen frischen Store und die
Konfiguration des aktuellen Batches. Nach einem Auftrag bleibt dort kein
Modell-/Datensatz-Store erhalten. Die bestehende Begrenzung gleichzeitig
materialisierter Teildatensätze und gepufferter Ergebnisse bleibt bestehen.

Einzelne Modellfehler werden weiterhin pro Fluss behandelt. Ein abgebrochener
oder nicht gestarteter Thread kann beim nächsten Batch ersetzt werden.
Beim Abschluss, fatalen Fehler oder Rust-Unwind werden die Kanäle geschlossen
und alle gestarteten Poolthreads gejoint. Gewöhnliche Worker-Protokollaufrufe
behalten ihre bisherige Threadlebensdauer je Batch.

Im direkten Abschlussbericht bezeichnet `parallel.thread_policy`
`reuse_per_build`. `threads_started` zählt neu gestartete Threads dieses
Batches; spätere Batches melden normalerweise null.
`pool_threads` nennt die vorhandenen Poolthreads. Flusszeilen desselben Slots
haben über Batchgrenzen hinweg dieselbe Thread-ID.

Diese Änderung beseitigt die wiederholte Threaderzeugung. Sie ist kein Beweis,
dass Allocator-Retention den beobachteten RAM-/Swap-Anstieg verursacht hat,
und keine harte Speichergrenze. Die Berichtszeilen und QA-Daten werden weiterhin
bis zum Abschluss gesammelt; vollständige Modelle werden nach Veröffentlichung
aus dem zentralen Store entfernt.

Für den nächsten DACH-Vergleich die ausführliche Phasendiagnose ausschalten:

```sh
RIVERFAHRPLAN_NATIVE_TRACE_MEMORY=0 make incremental ARGS="--native-cache-mib auto --jobs auto"
```

Zunächst die gewöhnlichen Speicher-/Timing-Zeilen um die zuvor auffälligen
Ziele 1900–2500 prüfen. Bei erneut stark wachsendem Swap abbrechen.
Ein vollständiger DACH-Lauf auf 30 GiB RAM ist weiterhin nicht abgenommen.

