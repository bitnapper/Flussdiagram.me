# Rust-Modus im regionalen Standardaufruf

Die [operativen Einstiegspunkte](native-operational-build.md) beschreiben die
Konfiguration für `make build`, `make incremental` und den öffentlichen Upload
sowie den separaten Python-Catchment-Schritt.

`flussdiagramme-regional-build` verbindet den bestehenden CLI-Einstieg mit dem
Rust-Build. Python übersetzt Optionen
und liest den Abschlussbericht; PBF-Import, Auswahl, Index, Fingerprints,
Review-State, Modelle und vollständige Website-Veröffentlichung laufen in Rust.
Der installierte Einstieg verwendet `regional_cli.main`. Parser und gemeinsame
Optionswerte liegen in `regional_cli.py` und `build_options.py`. Die Host- und
cgroup-RAM-Erkennung liegt in `system_memory.py`. Der CLI-Adapter benötigt die
Python-Standardbibliothek und startet den nativen Worker.

Nach Übernahme der neuen Konsolen-Zuordnung die bestehende Installation einmal
aktualisieren (in derselben virtuellen Umgebung wie bisher):

```sh
python -m pip install -e .
```

Build und Installation des Workers beschreibt das [Laufzeitprofil](native-runtime-profile.md).
Als Moduleinstieg steht auch `python -m flussdiagramme.regional_cli` bereit.

```sh
flussdiagramme-regional-build --build-engine rust \
  --rust-command /absolute/prefix/bin/flussdiagramme-catalogue-geometry \
  --runtime-config /absolute/runtime.json \
  --pbf-input /absolute/region.osm.pbf --osmium-command /absolute/osmium \
  --output /absolute/dist-region --region-bbox 9.8,51.5,11.2,52.2 \
  --layout-preset metro --jobs auto
```

Installation und Hostkonfiguration: [nativer Einstieg](native-runtime-profile.md).
Der öffentliche Ordner ist **`dist-region/site/`**. Der übergeordnete Ordner
enthält native Checkpoints und den Build-Report und wird nicht als Website
ausgeliefert. In bestehenden Konfigurationen mit einer expliziten Build-Engine
`BUILD_ENGINE=rust` setzen. Fehlende native Laufzeitoptionen führen zu einem Fehler.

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
Ausgabeordners liegen. Für bestehende Prüfstände akzeptiert der CLI reguläre
Dateien und weist Symlinks ab. Rust sperrt beim Schreiben eine benachbarte
`.lock`-Datei.

Die bestehenden Entscheidungen aus `build_deferrals.DEFERRALS` werden durch
den Entwicklungs-Exporter in das native Profil aufgenommen. Im regionalen
Rust-Modus sind sie aktiv. Der direkte native Einstieg aktiviert sie explizit
mit `--review-state DATEI`. Ohne diese Option bleibt sein bisheriger Vertrag
erhalten. Schema-127-Pläne können ein optionales `review`-Objekt mit
`state_path` und einer `decisions`-Map aus Kategorie und Begründung tragen.

Beim ersten Speichern übernimmt die Admin-Konsole die Vorgaben in das
optionale Feld `decisions` der Schema-1-Datei. Diese Liste ersetzt die
Profilvorgaben vollständig, auch wenn sie leer ist. Die lokalen `annotations`
enthalten Anzeigenamen und Notizen. Rust bewahrt sie beim Anlegen neuer
Vergleichsstände und übernimmt nur die Entscheidungen in den Build-Plan.
Der Editor prüft die Dateirevision und verwendet dieselbe Sperre wie der Build.

Rust berechnet den Datenfingerprint aus dem indizierten Teildatensatz mit
leeren Links und `{"review_schema":1}`.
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

Der Build-Report enthält die nativen Stufenzeiten. Die operative Abnahme und
die historischen Vergleichsmessungen sind unter
[Build und Upload](native-operational-build.md) dokumentiert.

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

Die damalige Reproduktion verwendete `scripts/check-native-regional-cli.py`
aus dem oben genannten Abnahmestand.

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
und dem letzten Batch. Die regionale CLI reicht stderr während des Prozesses
weiter. Der direkte Rust-Aufruf mit `--native-build` schreibt standardmäßig den
vollständigen JSON-Bericht auf stdout. Die Python-CLI fordert mit
`--cli-report summary` eine kompakte Ausgabe mit den Abschlusszahlen und
Problemmeldungen an. Bei `--stats` nutzt sie `--cli-report timings`, damit
Python die langsamsten Flüsse wie bisher aus den Phasenzeiten ermitteln kann.
Die Datei `build-report.json` bleibt in beiden Fällen vollständig. Für die
neue Option müssen Python-CLI und Rust-Binary gemeinsam aktualisiert werden.

Bei getrennter Finalisierung liest der Hauptprozess den Modellbericht
flussweise. Er schreibt die vollständigen Zeilen in eine temporäre Datei
und bei Bedarf parallel die gekürzten CLI-Zeilen in eine zweite Datei.
Das gilt auch bei Wiederverwendung des gesamten Builds. Nach Prüfung des
Zwischenstands ersetzt der fertige Bericht die bisherige Datei atomar.
Der vollständige Bericht wird direkt aus der Datei ausgegeben. Die
übrigen Berichtsfelder einschließlich der Dateilisten für Gewässer und
Website liegen während des Zusammenführens weiterhin im Speicher. Für
die temporären Dateien wird zusätzlicher Platz im Ausgabeverzeichnis
benötigt.

`--quiet` unterdrückt die
laufenden Meldungen, zeigt bei fatalen Fehlern aber die letzten 200 stderr-Zeilen.
Das neu gebaute Rust-Binary muss unter `BUILD_RUST_COMMAND` erreichbar sein.

Der Regressionstest umfasst 100.002 automatisch ausgewählte Ziele sowie
Duplikate und Ausschlüsse. Das ist kein vollständiger DACH-Build und keine
30-GiB-Speicherabnahme. Die bisherige Meldung
`native selection exceeds 100000 rivers` bezeichnete eine feste Anzahlgrenze,
keinen RAM-Peak oder OOM. Ein höheres `--native-cache-mib` beseitigt diese
Anzahlgrenze in einem alten Binary nicht.

## Speicheroptionen im nativen Build

Bei `--native-build`, `--build-rivers` und ihren Unterprozessen gelten
die folgenden Optionen standardmäßig als eingeschaltet. Ein normaler
Build benötigt dafür keine Umgebungsvariablen. Mit dem Wert `0` lässt
sich jede Option abschalten, mit `1` ausdrücklich einschalten. Die
Beispiele mit expliziten Werten dokumentieren die jeweilige Kombination.
Separate Worker-Sitzungen und Konverter behalten ihre bisherigen Vorgaben.

| Variable | Funktion |
| --- | --- |
| `FLUSSDIAGRAMME_NATIVE_PBF` | Native Auswahl bei unterstützten Snapshots und Filtern |
| `FLUSSDIAGRAMME_SHARED_PBF` | Vorfilterung vor dem Regionalimport oder dem Grenzprozess |
| `FLUSSDIAGRAMME_MAPPED_NODES` | Dateibasierte Koordinatentabellen |
| `FLUSSDIAGRAMME_REGIONAL_ARCHIVE` | Temporäre Teilnetze für die Modellberechnung |
| `FLUSSDIAGRAMME_REGION_PROCESS` | Separate Regionalvorbereitung bei aktivem Regionalarchiv |
| `FLUSSDIAGRAMME_BATCH_PROCESS` | Eigener Prozess für jede offene Modellgruppe |
| `FLUSSDIAGRAMME_AREA_ARCHIVE` | Dateibasierter Gebietsindex bei Flächenanreicherung |
| `FLUSSDIAGRAMME_AREA_PROCESS` | Separater Grenzprozess bei aktivem Flächenarchiv |
| `FLUSSDIAGRAMME_FINALIZATION_ARCHIVE` | Übergabe an die separate Finalisierung ohne zweiten Quellimport |

Die Archive benötigen freien Platz im temporären Verzeichnis und im
Ausgabeverzeichnis. Die Optionen aktivieren keine zusätzlichen Ausgaben.
Sie legen keine feste Obergrenze für den Arbeitsspeicher fest.

## Dateibasierte Knotenkoordinaten

Mit `FLUSSDIAGRAMME_MAPPED_NODES=1` schreiben Modellprozess,
Finalisierung und Replay Koordinaten jeweils in eine temporäre Datei unterhalb des Build-Verzeichnisses.
Ein normaler Testlauf mit eigener Ausgabe und lokalem Eingabeextrakt gelingt
beispielsweise mit folgendem Aufruf.

```sh
FLUSSDIAGRAMME_MAPPED_NODES=1 make build \
  ARGS="-v --jobs 1 --native-cache-mib 512 --output dist-mapped-test"
```

Bei mehreren PBF-Dateien führt der Import die Koordinaten jeder weiteren
Quelle mit der bisherigen sortierten Datei zusammen. Für aufsteigende IDs
je Quelle genügen je 256 KiB Lese- und Schreibpuffer und einzelne Knoten.
Die ID-Bereiche verschiedener Quellen dürfen sich überlappen. Bei gleichen
IDs bleibt die erste Position in der Eingabereihenfolge erhalten, die
zuletzt gelesenen Koordinaten gewinnen. Die alte und die neue Tabelle
benötigen während des Zusammenführens gleichzeitig temporären Plattenplatz.
Für jede zusätzliche Quelle wird die bisherige Tabelle einmal durchlaufen.

Fällt die ID innerhalb einer einzelnen Quelle ab, bleibt der bis dahin
zusammengeführte Bestand als schreibgeschützte Datei erhalten. Der Import
sammelt den Rest dieser Quelle in einer Hash-Tabelle im RAM und sortiert
die Änderungen vor dem nächsten Dateiwechsel oder dem Abschluss. Bei stark
unsortierten Eingaben kann dieser Rest entsprechend groß sein.

Die binäre Suche greift auf schreibgeschützte, vom Betriebssystem eingeblendete
Seiten zu. Pro Knoten werden 24 Bytes für ID und Koordinaten reserviert und
im Speicherbudget berücksichtigt. Die tatsächliche Zahl residenter Seiten
hängt vom Zugriffsmuster ab. Das Betriebssystem darf alle Seiten im RAM halten.
Die Datei verschwindet mit der letzten Referenz auf den regionalen Datensatz.
Es gibt keinen dauerhaften Cache zwischen Builds.

Knotenreihenfolge, Tags, Ways, Relationen und räumliche Indizes bleiben im
RAM. Die ausgewählten Flussdaten werden wie bisher separat materialisiert.
Externe Worker-Anfragen verwenden weiter den bisherigen Import. Mit
`FLUSSDIAGRAMME_MAPPED_NODES=0` lässt sich die Hash-Tabelle für den
Import außerhalb der isolierten Regionalvorbereitung und der Archivübergabe verwenden.

Ohne Übergabearchiv importiert die Finalisierung die PBF bei fehlendem Cache-Treffer erneut.
Für Gewässerflächen erzeugt sie Kataloggeometrien nur für erfolgreiche
Flüsse. Für die Veröffentlichung prüft sie einen gesetzten Gebietsausschnitt
direkt an den Liniensegmenten vor der JSON-Erzeugung. Danach wird der
Regionaldatensatz vor der Erstellung der Kacheln und der Website freigegeben.

## Regionale Vorbereitung in zwei Prozessen

`FLUSSDIAGRAMME_REGION_PROCESS=1` verlagert bei aktiviertem Regionalarchiv
die regionale Vorbereitung in zwei Prozesse. Das gilt auch für direkte
Fluss-Builds ohne `--waterbodies` und ohne `--publication` oder `--website`.
Der Prozess `region-import` importiert die PBF-Dateien, wählt die Ziele
aus, prüft die Struktur und partitioniert die Quelldaten. Er schreibt
Koordinaten, Originaldatensätze, reduzierte Indexdaten und Prüfergebnisse
in eine anonyme Datei. Erst nach erfolgreichem Prozessende liest
`region` diese Datei, prüft die Objektzahlen und baut Index und Archiv
auf. Die PBF-Dateien werden dafür kein zweites Mal gelesen. Die
Übergabedatei wird nach dem Einlesen freigegeben. Während des Einlesens
belegen sie und die wiederhergestellten temporären Dateien gleichzeitig
Platz im temporären Verzeichnis. Die Lesezeit zählt zu `import_seconds`.
Beide Prozesse enden vor der ersten Modellgruppe.

```sh
FLUSSDIAGRAMME_REGION_PROCESS=1 FLUSSDIAGRAMME_REGIONAL_ARCHIVE=1 \
FLUSSDIAGRAMME_BATCH_PROCESS=1 FLUSSDIAGRAMME_MAPPED_NODES=1 \
FLUSSDIAGRAMME_AREA_ARCHIVE=1 FLUSSDIAGRAMME_AREA_PROCESS=1 \
  make build ARGS="-v --jobs 1 --native-cache-mib 3072 --output dist-region-process"
```

Der Prozess `region` schreibt die Auswahl pro Fluss, gemeinsame Datensätze,
Koordinaten und ein Verzeichnis in eine temporäre Datei im Build-Verzeichnis.
Während der Übergabe benötigen das ursprüngliche Archiv und seine Kopie
gleichzeitig Plattenplatz. Der Koordinator bindet die Koordinaten und
gemeinsamen Datensätze schreibgeschützt ein. Die Auswahl wird je Fluss
gelesen. Unter anderem bleiben Knotentags, Tagreihenfolge, Verweise und
Prüfergebnisse im RAM. Die Ausgabe der separaten Finalisierung verwendet
weiterhin ihren eigenen Import bei fehlendem Cache-Treffer.

## Kurzlebige Modellprozesse pro Flussgruppe

`FLUSSDIAGRAMME_BATCH_PROCESS=1` startet im nativen Build für jede Gruppe
mit offenen Modelljobs einen eigenen Prozess. Die Größe bestimmt
`--native-model-batch-size`. Die Workerzahl gilt innerhalb der Gruppe.
Der Koordinator schreibt die ausgewählten Teilnetze einzeln in temporäre
Dateien im Build-Verzeichnis. Das Kind liest sie bei Bedarf, ohne die PBF
erneut zu importieren. Sein Budget entspricht dem verbleibenden Anteil des
konfigurierten Speicherbudgets. Nach der Modellberechnung übergibt es
die Ergebnisse über eine temporäre Datei und beendet sich vor der
Veröffentlichung. Der Koordinator prüft und speichert die Ergebnisse wie
bisher. Reine Cache-Treffer benötigen keinen Gruppenprozess.

Bei mehreren Workern übergibt der Koordinator auch die Knotenzahl jeder
Datei. Vor dem Einlesen fasst der Gruppenprozess aufeinanderfolgende
Aufträge zu einer Welle zusammen. Sie endet, sobald die angeforderte
Workerzahl erreicht ist oder das nächste Teilnetz die Summe über 524.288
Knoten heben würde. Ein einzelnes größeres Teilnetz läuft allein. Geteilte
Knoten zählen je Teilnetz, da jedes Modell eine eigene Kopie lädt. Erst nach
Abschluss einer Welle liest der Prozess die nächste ein. Die Ergebnisreihenfolge
bleibt erhalten. Im Bericht zeigt `parallel.waves` die tatsächliche Zahl
der Wellen.

Der Richtwert stammt aus dem Bayern-Vollbuild mit Vierergruppen. Die
Knotenzahl ist ein Näherungswert für den Speicherbedarf. Das konfigurierte
Speicherbudget wird weiterhin je Welle geprüft. Eine feste RSS-Obergrenze
ergibt sich daraus nicht. Ohne isolierten Gruppenprozess bleibt die
bisherige Aufteilung nach Workerzahl bestehen.

Der Modus benötigt zusätzlichen Plattenplatz und
Zeit für die Übergabe. Der Koordinator hält die regionale Auswahl während
der Kindlaufzeit weiter vor. Die protokollierten Prozessspitzen sind keine
Messung der gleichzeitigen RAM-Belegung. Mit `FLUSSDIAGRAMME_BATCH_PROCESS=0` bleiben die Jobs im
bisherigen Modellprozess.

## Temporäres Archiv für regionale Teilnetze

Mit `FLUSSDIAGRAMME_REGIONAL_ARCHIVE=1` trennt der Modellprozess
die regionale Auswahl von der Modellberechnung. Der Modus lässt sich mit
der dateibasierten Knotentabelle kombinieren.

```sh
FLUSSDIAGRAMME_MAPPED_NODES=1 FLUSSDIAGRAMME_REGIONAL_ARCHIVE=1 \
  make build ARGS="-v --jobs 1 --native-cache-mib 3072 --output dist-archive-test"
```

Der Modellprozess schreibt die Zuordnung von Knoten zu Ways direkt in
eine temporäre Datei. Ein erster Durchlauf bestimmt den Wertebereich der
Knoten-IDs. Wenn die Differenz zur kleinsten ID und die Eingabeposition
des Ways gemeinsam in 64 Bit passen, benötigt jedes Vorkommen schon beim
Sortieren 8 Bytes. Andernfalls bleiben es 16 Bytes. Der Prozess sortiert
im eingeblendeten Dateibereich nach Knoten-ID und Eingabeposition des Ways.
An Verzweigungen bestimmen die ursprünglichen Way-IDs die Reihenfolge.
Doppelte Zuordnungen werden übersprungen. Die binäre Suche liest den
Abschnitt eines Knotens. Die Zuordnung von Ways zu Relationen bleibt im RAM.

Beim Aufbau der räumlichen Indizes für Wasserflächen, Brücken,
Wasserrelationen und Bauwerke bestimmt GEOS zunächst die räumliche
Reihenfolge. Bei mehr als 1.000 Einträgen wird der jeweilige GEOS-Baum
danach freigegeben. Der Prozess schreibt ID und Begrenzungsrahmen in
dieser Reihenfolge in eine temporäre Datei. Ein Block enthält bis zu
100 Einträge zu je 40 Bytes. Im RAM bleiben die hierarchisch gruppierten
Blockgrenzen und bis zu 16 gelesene Blöcke je Datei. Die Suche prüft die
Grenzen von außen nach innen. Sie berücksichtigt auch bloße Randkontakte
und prüft jeden passenden Eintrag in der ursprünglichen Reihenfolge.
Ein Objekt ist auch dann nur einmal gespeichert, wenn es über mehrere
Gebiete reicht.

Kleinere Indizes und der Betrieb ohne Regionalarchiv nutzen weiterhin
GEOS direkt. Die Budgetschätzung reserviert wie bisher den Platz für den
Aufbau mit GEOS. Die Aufteilung betrifft die räumliche Suche während
der Flussauswahl. Der PBF-Import und die regionalen Quelldaten bleiben
davon unabhängig.

Anschließend berechnet der Modellprozess die Auswahl und Cache-Signatur
jedes Ziels. Er schreibt jeden ausgewählten Way und jede ausgewählte Relation
einmal in eine gemeinsame Datei. Für Ways und Relationen gibt es je eine
temporäre Datei mit den Positionen der archivierten Datensätze. Beim
Aufbau wird jeweils eine Liste der Quell-IDs sortiert und danach freigegeben.
Die Einträge belegen 24 Bytes je Quell-ID auf dem Datenträger. Im RAM
bleiben die erste ID jedes Blocks mit 128 Einträgen und pro Objekttyp
höchstens 256 geladene Blöcke. Beim Ersetzen eines geänderten Blocks
schreibt der Prozess diesen zurück. Nach der letzten Auswahl werden beide
Dateien und die zugehörigen Caches freigegeben.
Eine zweite Datei enthält pro Ziel die Knoten-IDs und die Verweise auf
die gemeinsamen Datensätze in Auswahlreihenfolge. Nur die Verweise und
Knoten-IDs wiederholen sich bei überlappenden Teilnetzen. Die Logmeldung
`regional archive ready` summiert beide Dateien ohne den temporären
Knoten-Weg-Index. Die Dateiseiten können während der Sortierung und beim
Lesen resident sein. Auch für spätere Cache-Treffer fällt die Vorbereitung
an. Die Zeit dafür erscheint im Log unter `regional archive prepared`.

Vor dem Aufbau des Gebietsindex werden der räumliche Regionalindex und die
vollständigen Way- und Relationstabellen freigegeben. Koordinaten, Knoten-Tags
und die Reihenfolge der Tags bleiben verfügbar. Der Koordinator liest nur
die Teilnetze der aktuellen Jobs. Nach der Modellphase wird die Archivdatei
geschlossen und entfernt. Weder der anfängliche Import noch die getrennte
Finalisierung sind damit speicherbegrenzt.
Bei direkten Fluss-Builds schreibt der Koordinator den vollständigen
Bericht nach der Modellphase. Dafür benötigt er weder einen separaten
Finalisierungsprozess noch einen weiteren PBF-Import.

## Temporäres Flächenarchiv

Mit `FLUSSDIAGRAMME_AREA_ARCHIVE=1` schreibt der Gebietsindex jedes
fertige Polygon als binäre GEOS-Geometrie (WKB) in eine temporäre Datei
im System-Tempverzeichnis. Der räumliche Index hält die Begrenzungsrechtecke
und Metadaten. Für die exakte Prüfung werden nur Kandidaten geladen.
Pro Abfragegruppe wird jede Geometrie höchstens einmal dekodiert. Nach
der Gruppe wird der Cache freigegeben, beim Schließen des Index die Datei.
Die Flussanreicherung bündelt bis zu 1024 Abfragen desselben Flusses.

Der Schalter ist unabhängig vom Regionalarchiv. Der Import und der Aufbau
aller Grenzpolygone bleiben erforderlich. Die Budgetprüfung verwendet
weiterhin die konservative Schätzung für den vollständigen Index.
Bei aktiviertem Flächenarchiv schreibt der PBF-Import die Grenzknoten
direkt ins temporäre Verzeichnis (24 Bytes je Knoten). Der Index liest
die Koordinaten aus derselben schreibgeschützten Datei. Nach dem Aufbau
der Polygone wird die Zuordnung freigegeben. Die Logmeldung
`mapped boundary nodes` zeigt die Dateigröße. Für die Budgetprüfung zählt
die gesamte eingeblendete Datei. Ihre Seiten können im RAM liegen.

Für Grenzknoten gilt dieselbe dateibasierte Zusammenführung wie für
Flussknoten. Die Quellsignatur berücksichtigt die Eingabereihenfolge.
Ohne Flächenarchiv werden die Grenzknoten nach der Signaturberechnung
im RAM sortiert. Auch Wege und Relationen bleiben dann bis zum Abschluss
des Polygonaufbaus im RAM.

Bei aktiviertem Flächenarchiv schreibt der Import Grenzwege und Relationen
laufend in eine weitere temporäre Datei. Im RAM bleiben die Reihenfolge
und je Objekttyp ein Verzeichnis der Dateipositionen. Bei mehrfachen IDs
zeigt der Eintrag auf den aktuellen Datensatz. Frühere Versionen belegen
bis zum Schließen der Datei weiterhin Platz. Die Logmeldung
`boundary archive` nennt die Zahl eindeutiger Wege und Relationen sowie
die Dateigröße einschließlich ersetzter Datensätze.

Signatur und Budgetprüfung lesen die Einträge nacheinander. Beim Aufbau
eines Polygons werden die aktuelle Relation und ihre Mitgliedswege geladen.
Einzelne große Relationen können entsprechend viel Arbeitsspeicher benötigen.
Gemeinsame Wege werden für die nächste Relation erneut gelesen. Nach der
Polygonbildung werden die Quelldateien und ihre Verzeichnisse freigegeben.
Das getrennte WKB-Archiv bleibt für die Flussabfragen verfügbar.

## Flächenaufbereitung in einem separaten Prozess

Bei aktivierter Flächenanreicherung und `FLUSSDIAGRAMME_AREA_ARCHIVE=1`
schaltet `FLUSSDIAGRAMME_AREA_PROCESS=1` einen separaten Vorlauf ein.

```sh
FLUSSDIAGRAMME_AREA_ARCHIVE=1 FLUSSDIAGRAMME_AREA_PROCESS=1 \
FLUSSDIAGRAMME_MAPPED_NODES=1 FLUSSDIAGRAMME_REGIONAL_ARCHIVE=1 \
  make build ARGS="-v --jobs 1 --native-cache-mib 3072 --output dist-area-process"
```

Der Vorlauf importiert Grenzen, berechnet die Quellsignatur und erzeugt
die Polygone. Er übergibt WKB-Daten, Dateipositionen, Begrenzungsrechtecke,
Metadaten und die bisherige Indexschätzung über eine temporäre Datei im
Build-Verzeichnis. Während der Übergabe liegen kurzzeitig zwei Kopien
der WKB-Daten auf dem Datenträger. Der Modellprozess wartet auf das
Ende des Vorlaufs, bevor er den regionalen PBF-Import startet. Er baut
den Suchindex erst bei der ersten Abfrage auf und lädt dann wie beim
Flächenarchiv nur passende Polygone. Die Datei wird nach der Nutzung
geschlossen und bei Abbruch mit dem Prozess freigegeben.

Die Meldung `area preparation completed` enthält die Speicherspitze des
Vorlaufs. Seine Dauer zählt zu `area_source_seconds`. Der spätere Aufbau
des Suchindex zählt zu `area_geos_seconds`. Die automatische Zielauswahl
folgt erst nach dem Vorlauf. Daher können auch leere Auswahlen oder
einzelne Cache-Treffer die Polygonbildung verursachen. Die Wiederverwendung
eines vollständig geprüften Builds überspringt weiterhin den Modellprozess.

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
FLUSSDIAGRAMME_NATIVE_PROFILE_CACHE=1 make incremental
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
Rust-Binary `make incremental ARGS="-v --native-cache-mib auto --jobs auto"`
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

Mit `FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` erzeugt der native Prozess zusätzlich
`Rust: memory trace {...}` auf stderr. Ohne exakt diesen Wert bleibt die
Diagnose aus. Der regionale CLI leitet die Zeilen wie andere Fortschrittsmeldungen
weiter; `--quiet` unterdrückt auch diese Meldungen.

Für das Regionalarchiv begrenzt `FLUSSDIAGRAMME_TRACE_ARCHIVE_TARGETS=2000`
die Detailmessung auf die ersten 2.000 Ziele. Sie setzt zusätzlich
`FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1` voraus. Ohne positive Anzahl bleiben
die Detailmesspunkte aus. `details.position` zählt ab eins.
`regional_selection_begin` und `regional_selection_ready` grenzen die
Auswahl ein, danach folgen `regional_signature_ready` und
`regional_records_written`. Bei einem Auswahlfehler endet die Folge mit
`regional_selection_failed`. Der Schreibmesspunkt erfasst auch das
Aktualisieren des Verzeichnisses. Die Auswahl ist zu diesem Zeitpunkt
noch nicht vollständig freigegeben. Unter macOS ergänzt
`FLUSSDIAGRAMME_TRACE_HEAP=1` die Heap-Werte in Bytes.

Die Ereignisse nennen Batch-Ziele, Fluss-ID, Thread, Zeit seit dem ersten
Trace-Ereignis und Prozesswerte in **KiB**. Linux und macOS liefern
`rss_kib` und `peak_rss_kib`, Linux zusätzlich `swap_kib`. Unter macOS
liefert Mach die Werte über `MACH_TASK_BASIC_INFO`. Ohne Messwerte bleibt
`process` leer. Die Ereignisse `before_pbf_import` und `after_pbf_import`
grenzen den ersten Import ein. Der Spitzenwert gilt seit Prozessstart.
Der RSS-Rückgang nach einer Freigabe zeigt nur die Änderung des residenten
Speichers. Der Allocator kann freigegebene Seiten zur Wiederverwendung behalten.
Alle Speicherwerte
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
FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=1 make incremental \
  ARGS="-v --native-cache-mib auto --jobs auto" 2>&1 | tee build-memory-trace.log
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
FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=0 make incremental ARGS="--native-cache-mib auto --jobs auto"
```

Zunächst die gewöhnlichen Speicher-/Timing-Zeilen um die zuvor auffälligen
Ziele 1900–2500 prüfen. Bei erneut stark wachsendem Swap abbrechen.
Ein vollständiger DACH-Lauf auf 30 GiB RAM ist weiterhin nicht abgenommen.


## Prozesswechsel beim Katalogbau

Wenn die Finalisierung die regionalen Quelldaten benötigt, übernimmt ein
eigener Prozess den PBF-Import, die aktivierte Gewässerveröffentlichung
und bei aktivierter Site-Veröffentlichung den Aufbau von Manifest und
Katalog. Das gilt auch für den diagnostischen Lauf mit `--finalize-from`.
Ein vollständiger Cache-Treffer überspringt diesen Import weiterhin.

Nach `isolated catalogue process exited` liest der wartende Prozess bei
einer neu zu erstellenden Site die vorbereiteten Dateien aus dem privaten
Build-Verzeichnis. Vorher prüft er die Signatur der Veröffentlichungsdaten
erneut. Die Phase `site_reload` misst das Einlesen. Erst danach folgen
Kacheln, Website und Installation. Die Ausgabesperre bleibt dabei erhalten.
Die temporären Übergabedateien werden mit dem Build-Verzeichnis entfernt.

Die Werte für `peak_rss` gelten jeweils für einen Prozess. Für das Maximum
des gesamten Builds müssen auch die gleichzeitig laufenden Prozesse,
insbesondere osmium während des Imports, erfasst werden.

## Optionaler Zwischenspeicher beim PBF-Import

Mit `FLUSSDIAGRAMME_MAPPED_NODES=1` und `FLUSSDIAGRAMME_STAGE_PBF=1`
schreibt osmium die gefilterten Daten pro Eingabe in eine temporäre Datei
im Arbeitsverzeichnis des Imports. Rust liest die Datei erst nach einem
erfolgreichen Prozessende. Beim Schließen wird die Datei entfernt.
Bei mehreren Eingaben bleiben die schon importierten Daten für die
Zusammenführung erhalten. Der zusätzliche Platzbedarf entspricht höchstens
einer gefilterten PBF-Datei pro gleichzeitig laufendem Import.

Beim osmium-Import ohne Zwischendatei liest Rust direkt aus der Pipe. Im Bayern-Vergleich senkte
die temporäre Datei zwar die gleichzeitige Belegung durch Rust, aber nicht
die gemessene Spitze des gesamten Prozessbaums.

## Nativer PBF-Filter für Snapshots

`FLUSSDIAGRAMME_NATIVE_PBF=1` aktiviert die Rust-Auswahl für gewöhnliche
PBF-Snapshots. Das ist bei nativen Builds der Standard. Bei
`FLUSSDIAGRAMME_NATIVE_PBF=0` verwendet der Import `osmium tags-filter`.
Auch `FLUSSDIAGRAMME_STAGE_PBF=1` wählt osmium, sofern die native
Auswahl nicht ausdrücklich mit `FLUSSDIAGRAMME_NATIVE_PBF=1` gesetzt ist. Andere Verwendungen von osmium,
etwa zum Lesen von Quelldaten für die Website, bleiben bestehen.

Unterstützt werden explizite Objekttypen n, w und r, auch kombiniert,
mit einem Schlüssel und optional einer Liste exakter Werte. Beispiele
sind `w/waterway`, `n/natural=spring` und `wr/boundary=administrative,national_park,protected_area`.
Schlüssel und Werte dürfen ASCII-Buchstaben, Ziffern, Unterstrich,
Doppelpunkt und Bindestrich enthalten. Für andere Ausdrücke, Dateien
ohne die Endung `.pbf` und `.osh.pbf` bleibt die gesamte Auswahl bei osmium.
Der native Pfad ist für Snapshots mit einer Version je Objekt ausgelegt.

Der erste Durchlauf vermerkt pro Wegblock die Dateiposition und die
kleinste und größte Weg-ID. Er sammelt die Knoten-IDs direkt passender
Wege sowie die Mitglieds-IDs der Relationen. Nach der rekursiven Auswahl
der Relationen werden die Mitgliedslisten freigegeben. Für zusätzlich
benötigte Wege liest Rust nur die Blöcke erneut, deren ID-Bereich noch
gesuchte Wege enthalten kann. Die Bereiche dürfen sich überschneiden.
Der Index gilt nur für die gerade geöffnete Datei. Der abschließende
Durchlauf übernimmt die ausgewählten Objekte und zusätzlich direkt
passende Knoten in Eingabereihenfolge. Jede Eingabedatei hat eine eigene
Auswahl. Die Daten früherer Eingaben bleiben zum Zusammenführen erhalten.

Im letzten Durchlauf prüft Rust die Knoten-IDs und die Tag-Verweise
direkt im entpackten PBF-Block. Nur ausgewählte Knoten erhalten eigene
Objekte mit Koordinaten und Tag-Listen. Bei dicht kodierten Knoten werden
die Differenzen übersprungener Knoten in die nächste übernommene Position
eingerechnet. Das Entpacken des Blocks und das Lesen der Differenzen bleiben
erforderlich. Die Auswahl verändert die Reihenfolge der Knoten nicht.

## Regionaldaten im selben Build weiterreichen

Mit `FLUSSDIAGRAMME_FINALIZATION_ARCHIVE=1` schreibt der regionale Import
vor der Auswahl der Modellobjekte ein temporäres Archiv neben das
Ausgabeverzeichnis. Die Koordinaten werden in diesem Modus dateigestützt
gehalten. Beim Erzeugen der Flussgruppen schreibt der Prozess jede Gruppe
direkt ins Archiv, bevor der regionale Auswahlfilter angewandt wird.
Das Archiv enthält die Flussgruppen in Katalogreihenfolge,
die Wege dieser Gruppen sowie mögliche Gewässerpolygone mit ihren
Mitgliedswegen. Für die Polygone und ihre Mitglieder bleiben die Tags
und ihre ursprüngliche Reihenfolge erhalten. Knoten-Tags und die
Knotenreihenfolge entfallen. Das separat schaltbare
`FLUSSDIAGRAMME_REGIONAL_ARCHIVE` für Modellteilmengen kann parallel aktiv
sein. Der native PBF-Filter ist für diese Übergabe optional.

Der Supervisor hält das private Verzeichnis über den Prozesswechsel
hinweg. Die Finalisierung prüft weiterhin die Eingabesignatur und die
Flussdateien. Der Katalogprozess prüft die Archiv-Prüfsumme, lädt die
Daten unter dem bestehenden Speicherlimit und vergleicht die im Archiv
gespeicherten ursprünglichen Importzahlen mit dem Build-Bericht.
Eine beschädigte Übergabe bricht die Finalisierung ab. Beim Einlesen
entsteht vorübergehend eine weitere Koordinatendatei. Der Katalogprozess
liest die gespeicherten Gruppen für die Veröffentlichung und die
Gewässerauswahl jeweils einzeln. Beide Durchläufe verwenden dieselben
Koordinaten und Weggeometrien.

Das Archiv wird bei regulärem Abschluss oder einem zurückgemeldeten
Fehler entfernt. Nach einem harten Abbruch des Supervisors kann ein
Verzeichnis mit dem Präfix `.regional-snapshot-` zurückbleiben. Es wird
nicht für spätere Builds verwendet. Ein eigenständiges `--finalize-from`
importiert die PBF weiterhin selbst. Die separate Grenzaufbereitung bleibt
unverändert. Bei einem vollständigen Cache-Treffer der Finalisierung wird
das Archiv nicht eingelesen.

## Gemeinsame Vorfilterung für Grenzen und Gewässer

Bei aktivierter Flächenanreicherung kann der Grenzprozess die Quelldaten
für beide Importe gemeinsam vorfiltern. Dafür gelten diese Einstellungen.

```sh
export FLUSSDIAGRAMME_NATIVE_PBF=1
export FLUSSDIAGRAMME_AREA_ARCHIVE=1
export FLUSSDIAGRAMME_AREA_PROCESS=1
export FLUSSDIAGRAMME_SHARED_PBF=1
```

Der native Filter ermittelt die Vereinigung der benötigten Objekte samt
Referenzen. Er schreibt pro Eingabe eine temporäre Datei mit unkomprimierten
Datenblöcken und den ursprünglichen Zeichenkettentabellen in das private
Build-Verzeichnis. Die Dateien dienen nur dem internen Datenaustausch.
Grenzprozess und Regionalimport filtern diese Daten nacheinander nach
ihren jeweiligen Regeln. Die Eingabereihenfolge bei überlappenden
Auszügen bleibt erhalten. Die Zeit der Vorfilterung zählt zu
`area_source_seconds`. Nach der regionalen Vorbereitung werden die Dateien
entfernt. Für nicht unterstützte Filter oder Eingabetypen bleiben die
getrennten Importwege aktiv.

Auch ohne `--areas` lässt sich die Vorfilterung bei einem isolierten
Regionalimport nutzen. Das gilt auch bei direkter Auswahl mit `--river-id`.

```sh
export FLUSSDIAGRAMME_NATIVE_PBF=1
export FLUSSDIAGRAMME_SHARED_PBF=1
export FLUSSDIAGRAMME_REGIONAL_ARCHIVE=1
export FLUSSDIAGRAMME_REGION_PROCESS=1
```

Der Vorfilter verwendet dann nur die Gewässerfilter. Er beendet sich,
bevor der Regionalimport die temporären Dateien öffnet. Damit fällt der
Speicher für die Auswahl aus den Originaldateien vor dem Aufbau der
regionalen Tabellen wieder frei. Die Vorfilterzeit zählt in diesem Fall
zu `import_seconds`. Der zusätzliche Durchlauf benötigt temporären
Plattenplatz. Mit `FLUSSDIAGRAMME_SHARED_PBF=0` entfällt er.

Mit `FLUSSDIAGRAMME_FINALIZATION_ARCHIVE=0` liest der Katalogprozess
bei der anschließenden Finalisierung wieder die ursprünglichen Quelldateien.
