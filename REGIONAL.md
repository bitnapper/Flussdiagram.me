# Regionaler Build

PBF-Import, Graphaufbau, Hydrologie, Flächenzuordnung, Diagramme, Katalog und
Veröffentlichung laufen ausschließlich in Rust. Es gibt keinen Python- oder
Compare-Build mehr. Python bleibt für Betriebshelfer, Admin-Oberfläche,
Wikidata, GKZ und Höhenwerkzeuge.

## Voraussetzungen

- Rust-Worker: `cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml`
- Betriebshelfer: `pip install .`, zur Entwicklung `pip install -e '.[dev]'`
- `osmium-tool` für den Befehl `osmium fileinfo` separat installieren.
- GEOS-/PROJ-Laufzeitprofil gemäß [nativer Laufzeitkonfiguration](docs/native-runtime-profile.md).

## Einrichtung im Checkout

```sh
git clone git@github.com:bitnapper/Flussdiagram.me.git
cd Flussdiagram.me
rustup target add wasm32-unknown-unknown
make setup && . .venv/bin/activate
test -e config/build.local.conf || cp config/build.conf.example config/build.local.conf
```

`make setup` installiert das Python-Paket `osmium` mit dem Befehl
`pyosmium-up-to-date` für inkrementelle PBF-Updates. `make update-pbf`
findet ihn in `.venv/bin` auch ohne Aktivierung der Umgebung.

`make setup` prüft vor der Installation, ob Python 3.10 oder neuer läuft.
Eine vorhandene `.venv` hat Vorrang. Ist sie veraltet, deaktiviere sie,
benenne sie um und erstelle mit `make setup PYTHON=/pfad/zu/python3` eine neue.

Öffne anschließend `config/build.local.conf`. Für DACH sind diese Werte ein Ausgangspunkt. Wenn der Catchment-DE-Import aktiviert ist, installiere auch `ogr2ogr` aus GDAL.

```sh
PBF_REGIONS='europe/dach'
BUILD_OUTPUT=dist-dach
BUILD_ENGINE=rust
BUILD_JOBS=auto
BUILD_NATIVE_CACHE_MIB=auto
```

```sh
make update-pbf
make build
```

`make update-pbf` nutzt vorhandene PBFs und Geofabrik-Replikationsdaten, soweit
deren Zustand ein inkrementelles Update zulässt. Bei gültigen Replikationsdaten
zeigt es den lokalen und den verfügbaren Stand mit UTC-Zeit und Sequenznummer
untereinander an. Ist die lokale Sequenz aktuell, endet die Prüfung für diese
Region ohne PBF-Download. Andernfalls lädt das Skript die Änderungen.
Ein vollständiger Download
bleibt für fehlende oder unbrauchbare Ausgangsdateien erforderlich.
Vor dem Austausch liest Osmium den gesamten Download. Bei großen Regionen kann
diese Prüfung nach Abschluss der Übertragung noch einige Zeit dauern.
Ein Lesefehler, fehlende Knoten, ein fremder Replikationsserver oder ein
erkennbarer Rückschritt bei Zeitstempel oder vergleichbarer Sequenznummer
lassen die bisherige PBF und ihre HTTP-Header unverändert.

`make build` ersetzt den ausgewählten `dist-*`-Build nach den vorhandenen
Pfad- und Eingabeprüfungen. Für Folgeläufe nach einem Daten- oder Codeupdate behält `make incremental`
unveränderte Ergebnisse. Nach erfolgreicher Website-Erstellung bereinigt
`make incremental` den internen Fluss-Cache unter `rivers/` anhand der aktuellen
Katalogauswahl. Maßgeblich sind alle angegebenen PBF-Dateien zusammen. Für
andere Regionen deshalb ein eigenes Ausgabeverzeichnis verwenden. Bei einer
Auswahl nach ID oder Bounding Box entfällt die Bereinigung.

Bei `make incremental` dürfen sich Workerzahl, Batchgröße und RAM-Budget
ändern. Auch reine Änderungen in den Rust-Modulen für Workerwahl,
Speichermessung, Laufzeiten und Speicherprotokolle lassen den Cache gültig.
Das gilt auch für die Verteilung der Ausgabekontrolle auf Worker in
`native_build_verification.rs`. Die Dateiauswahl, das Prüfsummenformat
und die Regeln für die Wiederverwendung in `native_build_noop.rs` bleiben
Teil der Worker-Signatur. Auch bei unveränderter Signatur prüft Rust alle
erfassten Ausgabedateien und den Build-Bericht. Beim Wechsel auf die
getrennte Prüfsteuerung ändert sich die Signatur einmalig, weil sich
auch das Buildskript geändert hat. Das Ausgabeverzeichnis kann bestehen bleiben.

Alle anderen Rust-Quellen fließen standardmäßig in die Prüfsumme ein.
Das gilt auch für neue Module. Die Ausnahmen stehen in
`rust/catalogue-geometry/build.rs` und dürfen keine fachliche Logik enthalten.
Ein Wechsel der Rust-Toolchain, des Build-Profils, der Abhängigkeiten oder
der `osmium`-Programmdatei kann weiterhin einen Neuaufbau auslösen.

Beim ersten Lauf nach der Umstellung auf Cache-Schema 4 werden die
bisherigen Ergebnisse einmal neu berechnet. Das Ausgabeverzeichnis kann
bestehen bleiben. Danach nennt `whole-build reuse unavailable` die geänderten
Komponenten, etwa `inputs` (PBF), `worker` (Rust-Code und Build-Umgebung)
oder `website` (Webressourcen). Wenn der Gesamtbuild erneut läuft, prüft Rust die
vorhandenen Flussdaten einzeln auf Wiederverwendbarkeit.

Mit `make incremental ARGS="--stats"` zeigt Rust bei vollständiger
Wiederverwendung die Prüfzeiten in Sekunden. `inputs` umfasst die PBF-Dateien,
die Laufzeitbibliotheken und die Website-Konfiguration. `outputs` misst die
Prüfung der Ausgabedateien, `report_read` und `report_write` die Verarbeitung
des Build-Berichts. Diese Zeiten sind in der Gesamtlaufzeit enthalten.
Unter Unix zählt `hardlink_hits` die eingesparten Lesevorgänge für zusätzliche
Hardlinks. Alle Prüf-Worker teilen sich pro Durchlauf einen Cache für bis zu
196.608 verschiedene mehrfach verlinkte Dateien. Er wächst nach Bedarf.
Da Rust zuerst die Arbeitsverzeichnisse und danach `site/` prüft, bleiben
bereits gespeicherte Prüfsummen bis zum Ende des Durchlaufs verfügbar.
Bei vollem Cache liest und prüft Rust weitere, bisher unbekannte Hardlinks
bei jedem Auftreten. `hardlink_bypasses` zählt diese Lesevorgänge einschließlich
des ersten Zugriffs auf die jeweilige Datei. Jeder Pfad fließt weiterhin in
die Prüfsumme ein.

Beim Einlesen des Build-Berichts verarbeitet Rust die QA-Befunde und
Gebietseinträge einzeln. Die Dateilisten der Website und der stehenden
Gewässer übernimmt Rust ebenfalls eintragsweise, sowohl aus dem Ergebnis
der Finalisierung als auch bei vollständiger Wiederverwendung. Die Prüfsumme
in der Übergabedatei muss zum Modellbericht passen, bevor Rust die Listen
übernimmt. Bei vollständiger Wiederverwendung wird auch die Flussauswahl
eintragsweise gelesen. Bereits als wiederverwendet markierte, erfolgreiche Flüsse mit
zurückgesetzten Zeiten können unverändert übernommen werden.

Zu Beginn der Finalisierung liest Rust die Flusseinträge aus dem ausstehenden
Build-Bericht einzeln. Rust schreibt die Dateilisten erfolgreicher Flüsse als
kompaktes JSON in eine temporäre Datei im Ausgabeverzeichnis. Im Speicher
bleiben die IDs und die Positionen der Listen. Nach dem Sortieren prüft Rust
alle IDs auf Duplikate, auch bei unterschiedlichen Statuswerten, und entfernt
anschließend die IDs der nicht erfolgreichen Flüsse.

Erst wenn die Prüfsumme des Berichts, die Eingaben und die Laufzeitumgebung
stimmen, öffnet Rust die Flussdateien. Für die Prüfung und die Signaturen liest
Rust jeweils eine Liste in der Reihenfolge der sortierten IDs. Beim Schreiben
von `rows.json` benötigen beide Dateien vorübergehend Platz. Die temporäre
Datei mit den Listen wird vor dem Katalogprozess, bei einem Cache-Treffer
oder bei einem Fehler automatisch geschlossen und entfernt.

Für die Katalogerstellung übergibt Rust die Dateiangaben erfolgreicher
Flüsse in der temporären Datei `rows.json`. Vor dem regionalen Import liest
Rust die Einträge einzeln. Für die Veröffentlichung oder die Verarbeitung
stehender Gewässer behält der Katalogprozess nur die sortierten Fluss-IDs.
Beide Schritte verwenden dieselbe Liste. Ihre Reihenfolge bestimmt die
Einträge im Manifest. Mit binärer Suche prüft Rust für jeden Fluss im
Katalog, ob ein Diagramm verfügbar ist. Für die Signatur verarbeitet Rust
jeweils nur die Dateiliste eines Flusses. Jeder Durchlauf prüft die
SHA-256-Summe der gesamten Übergabedatei.

Rust legt die Listen vorübergehend im Ausgabeverzeichnis ab. Dafür muss
während des Schreibens zusätzlich zum bisherigen und zum neuen Bericht
Platz für die ausgelagerten Listen vorhanden sein. Die temporären Dateien
werden beim Schließen freigegeben. Der Bericht wird erst nach erfolgreicher
Prüfung der Eingabedatei und vollständigem Schreiben ersetzt.

Beim nativen Build schreibt Rust die Einträge der stehenden Gewässer einzeln
in eine temporäre Indexdatei. Dadurch entfällt das vollständige Einlesen
eines separaten Manifests. Rust ergänzt Geometrien, Befunde und Fluss-IDs
und legt den fertigen Index als `waterbodies/index.json` im temporären
Verzeichnis ab.

Beim Schreiben bildet Rust pro Gewässer aus den sortierten Dateipfaden,
Größen und SHA-256-Werten eine fortlaufende Prüfsumme über alle Detaildateien.
Beim Erstellen der Dateiliste liest Rust jede neue Detaildatei einmal und
prüft die Gesamtsumme vor der Übernahme. Der separat erzeugte Index erhält
wie bisher einen eigenen Eintrag in der Dateiliste. Bei inkrementellen Builds
vergleicht Rust die komprimierten Daten direkt mit der bisherigen Datei,
um bei identischem Inhalt den Zeitstempel zu erhalten.

Die Speicherschätzung berücksichtigt den Puffer für die ausgelagerte Liste,
die Dateiangaben eines Gewässers und die Sortierung der Verzeichnisnamen.
Die Geometriebefunde und die Zahl der Namen wachsen weiterhin mit der Region.

Wenn nur Teile eines Builds wiederverwendbar sind, prüft Rust die privaten
Zustandsdateien von Website und stehenden Gewässern einzeln. Die Dateilisten
werden beim Lesen in temporäre Dateien geschrieben und für die Prüfung der
Ergebnisprüfsumme sowie den Vergleich mit dem Verzeichnis erneut gelesen.
Für die Website und stehende Gewässer sortiert Rust je Verzeichnis nur
Namen und Dateitypen. Dabei nutzt es dieselbe kompakte Namensdarstellung
wie die Ausgabekontrolle bei vollständiger Wiederverwendung. Fehlende,
zusätzliche oder geänderte Dateien verhindern die Wiederverwendung des
betroffenen Bestands. Die Zustandsdateien behalten ihr bisheriges Format.

Die Ausgabekontrolle prüft große Verzeichnisse mit bis zu vier Workern.
`--jobs auto` lässt nach Möglichkeit einen CPU-Kern frei und rechnet nach
1024 MiB Reserve mit 64 MiB pro Prüf-Worker. Ab 1280 MiB verfügbarem RAM
und fünf logischen CPUs sind damit vier Prüf-Worker möglich. Alle Worker
teilen sich den Hardlink-Cache. Für die Sortierung hält Rust je Verzeichnis
eine Namensliste im Speicher. Unter Unix speichert es Namen bis 22 Byte
direkt in der Liste. Längere Namen erhalten eigenen Speicher. Die Sortierung
verwendet in beiden Fällen die ursprünglichen Bytes des Dateinamens.
Der Speicherbedarf der Liste wächst weiterhin mit der Anzahl der Einträge.
Mit `--jobs 1` läuft die Prüfung seriell.
Bei höheren expliziten Werten gilt die Obergrenze von vier nur für die
Ausgabekontrolle. Kleine Verzeichnisse kann ein Worker allein bearbeiten.
Die Prüfsumme berücksichtigt alle Pfade in sortierter Reihenfolge.

Unter `--stats` zeigt `workers` die gewählte Obergrenze. `walk_sum` summiert
die Zeiten für Verzeichniszugriffe, Metadaten und Pfadverarbeitung,
`file_sum` die Zeiten für das Lesen und Hashen der Dateien einschließlich
Hardlink-Abfragen. Die Worker arbeiten gleichzeitig, daher können die
Summen über der verstrichenen Zeit `outputs` liegen.

Geschützt bleiben fehlgeschlagene, zurückgestellte, zur Prüfung vorgemerkte und
explizit ausgeschlossene Kennungen. Das Programm entfernt nur vollständige
Cache-Verzeichnisse mit gültigen Prüfsummen und ohne zusätzliche Dateien.
`build-report.json` nennt unter `cleanup` die Anzahl entfernter Verzeichnisse
(`removed`), übersprungener Kandidaten (`skipped`) und die geschätzten
freigegebenen Bytes (`freed_bytes`). Unter Unix zählen nur belegte Dateiblöcke
ohne weitere Hardlinks. Der separate GKZ-Import läuft anschließend.

Standardmäßig erzeugen `make build`, `make incremental` und die Admin-Oberfläche
eine komprimierte JSON-Datei je Gewässer. Der Browser zeichnet das Diagramm
mit WebAssembly. Für vorab erzeugte SVGs setze `BUILD_BROWSER_DIAGRAMS=0`
in `config/build.local.conf`. Dann entfällt die Installation des WebAssembly-Ziels.
Ein Formatwechsel ist mit `make incremental` im bisherigen Ausgabeordner möglich.
Dabei werden die Gewässer neu verarbeitet. Die Bereinigung entfernt nur geprüfte,
veraltete Checkpoints ohne zusätzliche Dateien.

Die Make-Ziele verwenden die vorhandene `.venv` ohne Aktivierung.
`make setup` aktualisiert pip in der lokalen Umgebung und installiert die Betriebshelfer.
`make build` und `make incremental` lassen Cargo den lokalen Release-Worker bei Bedarf neu bauen.
Ein abweichender Worker aus `BUILD_RUST_COMMAND` oder `--rust-command` wird direkt verwendet.
Bei `make incremental` vergleicht der Rust-Build neu erzeugte Katalogkacheln und
`web-index.json` mit der bisherigen Website. Bei identischem Inhalt übernimmt
er die bisherige Datei per Hardlink samt Änderungszeit. Ist kein Hardlink
möglich, schreibt er die neue Datei. Auch neu berechnete `river.json.gz` und
`waterbody.json.gz` übernehmen bei identischen Bytes die bisherige Änderungszeit
aus dem lokalen Build-Cache, sofern das Dateisystem dies zulässt.
Die Vergleiche laufen blockweise. Ein Vollbuild mit `make build` entfernt
diese Vergleichsdaten vor der Neuberechnung.

Der Rust-Build verwaltet Wiederverwendung und Abhängigkeiten. Der frühere
Python-Rendercache und `--resume` wurden entfernt.

Bestehende Konfigurationen mit `BUILD_ENGINE=python` müssen auf `rust` geändert
werden. Andere frühere Backend-Optionen werden nicht mehr akzeptiert.

## Direkter Aufruf

```sh
python scripts/create-native-runtime-config.py config/native-runtime.json
flussdiagramme-regional-build \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry \
  --runtime-config config/native-runtime.json \
  --pbf-input var/pbf/dach-latest.osm.pbf \
  --output dist-dach --layout-preset metro --jobs auto
```

Mehrere `--pbf-input` sind möglich. `--native-cache-mib auto` ermittelt ein
Schätzbudget und lässt mindestens 1024 MiB oder ein Viertel des verfügbaren
RAM als Reserve frei, je nachdem, was größer ist. Unter macOS schätzt der
Build den verfügbaren RAM aus freien und inaktiven Seiten laut `vm_stat`.
Unter Linux berücksichtigt er `MemAvailable` und vorhandene cgroup-Limits.
Das Budget begrenzt die RSS nicht. `--jobs N` erlaubt 1 bis 32
Worker. `--native-model-batch-size` begrenzt die gemeinsam gehaltenen Modelle.
`--verbose` zeigt zusätzliche Fortschrittsmeldungen, `--stats` eine Statistik.

Nach der Auswahl der Flüsse legt `--jobs auto` die Zahl der Modell-Worker
einmalig fest. Unter macOS schätzt Rust den dann verfügbaren RAM aus freien
und inaktiven Seiten wie bei `vm_stat`. Unter Linux gelten weiterhin
`MemAvailable` und die cgroup-Grenzen. Nach 1024 MiB Reserve rechnet Rust
mit 512 MiB pro Worker. Es laufen mindestens ein und höchstens vier Worker,
abhängig von CPU-Zahl und Aufgaben. Fehlt der Messwert, gelten nur diese
Grenzen. Eine explizite Workerzahl umgeht die automatische RAM-Prüfung.

Beim regionalen Import berücksichtigt die Schätzung die reservierte Kapazität
der Way-Tabellen. Häufig gemeinsam genutzte Tag-Sammlungen zählen pro Datensatz
nur einmal. Die Knotenlisten der Ways zählen weiterhin vollständig, auch wenn
sie in einer Datei liegen. Spätere Phasen wie der Indexaufbau prüfen ihren
Speicherbedarf erneut.

Mit `--wikidata-id Q123` beziehungsweise `R123`/`W123` lässt sich eine Auswahl
bauen. Das Argument ist wiederholbar. `--region-bbox WEST,SÜD,OST,NORD`
begrenzt die Veröffentlichung; ausgewählte Gewässer behalten ihren im PBF
vorhandenen vollständigen Verlauf. PBFs mit ausreichendem Puffer verwenden.

### Automatische Flussauswahl

Bei `--all-rivers` prüft Rust vor der Modellberechnung, ob ein nutzbarer
Hauptlaufabschnitt vorhanden ist. Bereits ein Abschnitt mit zwei verschiedenen
vorhandenen Knoten genügt, auch wenn weitere Mitglieder fehlen. Der Bericht
führt übersprungene Ziele unter `selection.skipped` mit ID und Grund auf.
Die Zusammenfassung zählt sie getrennt nach Ursache.

- `skipped_incomplete_extract` bedeutet, dass Hauptlaufwege oder Knoten fehlen
  und kein nutzbarer Hauptlaufabschnitt gefunden wurde.
- `skipped_standing_water` kennzeichnet Wasserflächen ohne Fließstrecke.
  Die Verarbeitung als stehendes Gewässer bleibt unabhängig davon möglich.
- `skipped_water_supply` kennzeichnet reine Wasserversorgungsleitungen.
  Unterstützte Fließstrecken wie `waterway=pressurised` bleiben zugelassen.

Diese Ziele bekommen einen Hinweis in der strukturellen QA. Sie zählen weder
als verarbeitete Flüsse noch als Modellfehler. Vorhandene Cache-Verzeichnisse
bleiben bei der Bereinigung erhalten. Unbekannte Gewässertypen und fehlerhafte
Geometrien durchlaufen weiterhin die Modellprüfung. Explizite ID-Aufrufe
verwenden die bisherige Diagnose inklusive Fehlerstatus.

## Ausgabe und Veröffentlichung

Enthält der Katalog dieselbe OSM-Multipolygonrelation als stehendes Gewässer
und als Fluss ohne Diagramm, veröffentlicht die Website nur den See, sofern
sämtliche Wege des Flusseintrags zum Umriss gehören und keiner eine
Fließstrecke ist. Die OSM-Weg-IDs bleiben beim See im Kartenkatalog erhalten.
Eine gemeinsame Wikidata-ID genügt für diese Zusammenführung nicht.

Ist ein geschlossener Weg oder ein Multipolygon zugleich als stehendes Gewässer
und als Fließstrecke getaggt, meldet die strukturelle QA
`ambiguous_waterway_identity` mit einem Verweis auf das OSM-Objekt.
Fehlt zusätzlich `water=*` bei `natural=water`, bleibt der Hinweis
`missing_water_type` erhalten. Bei identischer Veröffentlichungs-ID hat das
erfolgreich erzeugte Flussdiagramm Vorrang. Getrennte Wasserflächen mit
derselben Wikidata-ID können weiterhin unter ihrer eigenen OSM-ID erscheinen.

Bei der Berechnung von Haupt- und Nebenläufen zählt ein als Fließstrecke
genutzter OSM-Weg nicht als eigene Wasserpassage. Das gilt auch für eine
zugehörige Fließgewässerrelation mit einem Außenweg des Laufs. Eine separate
See- oder Teichfläche bleibt als Passage möglich, auch wenn sie dieselbe
Wikidata-ID trägt. Die strukturelle QA bleibt davon unabhängig.

Der öffentliche Bestand liegt unter `dist-dach/site/`. Nur diesen Ordner
veröffentlichen. Berichte, Cache- und Review-Zustand liegen außerhalb des
öffentlichen Bestands. Fehler einzelner Gewässer werden im Build-Report
erfasst; `--fail-on-render-error` macht solche Fehler zum fehlgeschlagenen Lauf.

Die Wrapper `make build` und `make incremental` können anschließend den
konfigurierten GKZ-Import ausführen. Dieser Import bleibt ein Python-Helfer
und gehört nicht zum doppelten Gewässermodell- oder Renderprozess.

Bei `make incremental` kann die gesamte GKZ-Prüfung entfallen. Dafür muss
Rust den Website-Bestand im aktuellen Lauf bestätigt haben. Der Wrapper
vergleicht die Prüfsummen des nativen Bestands, des lokalen Catchment-DE-Archivs,
der Importlogik und der GKZ-Ausgaben einschließlich Index, Berichten und
Polygonen. Bei einem Treffer bleiben die Dateien und ihre Zeitstempel erhalten.
Der Bericht beschreibt dann den letzten tatsächlich ausgeführten Import.

Der Wrapper speichert den Prüfstand in `.native-catchments.json` neben
`build-report.json`, sobald ein erfolgreicher Import mit bereits vorhandenem
Quellarchiv vorliegt. Fehlt der Prüfstand oder schlägt die Prüfung fehl,
läuft der normale Import. `make catchments` startet ihn jederzeit separat.
Mit `make catchments ARGS="--refresh"` lässt sich das amtliche Archiv
ausdrücklich aktualisieren.

Die Admin-Oberfläche (`flussdiagramme-admin`) übernimmt `BUILD_OUTPUT` aus der
lokalen Konfiguration. Mit `--output` lässt sich der Pfad überschreiben. Sie kann vollständige
und inkrementelle Builds sowie gezielte Neuberechnungen starten. SVG-Ausgaben
aus gespeicherten Modellen laufen ebenfalls über Rust.

Unter **Karte & Prüfliste** öffnet **Gewässer zurückstellen** die Eingabe für
Kategorie, Begründung und private Notizen. **Zurückstellungen** zeigt die Liste
nach Kategorie und Gewässername. Dort lassen sich Einträge bearbeiten und
aufheben. Aufheben löscht auch Notizen und den gespeicherten Vergleichsstand.
Die Entscheidung gilt beim nächsten regionalen Build für diese Ausgabe.
Einzelne QA-Befunde lassen sich weiterhin unabhängig davon ausblenden.

Bei geänderten OSM-Daten bleibt das Gewässer zurückgestellt und erscheint
als **Erneut prüfen**. Nach der Prüfung kann man den letzten gemeldeten
Datenstand bestätigen oder das Gewässer wieder freigeben. Einfaches Speichern
einer Notiz verändert den Vergleichsstand nicht.

Die Konsole verwendet die Standarddatei `<Ausgabe>-review-state.json` neben
dem Ausgabeordner. Die Begründung erscheint im Build-Bericht. Private Notizen
bleiben in der lokalen Datei. Ein abweichender CLI-Pfad über `--review-state`
verwaltet einen eigenen Prüfstand.

`make upload` beziehungsweise `scripts/upload.sh` übernehmen den ausgewählten
öffentlichen Bestand. Der Upload arbeitet auch mit einem expliziten
`--source` und benötigt dafür keine alternative Build-Engine.
Während des Transfers halten Kommandozeile und Admin-Interface Lesesperren für
den Build. Läuft bereits ein schreibender Build für dieses Ziel, bricht der
Upload vor dem Start von rsync ab. Das gilt auch für `--dry-run`.

Die Vollindizes `site/manifest.json` und `site/catalogue.geojson` bleiben lokal
für die Build- und Admin-Werkzeuge erhalten. Der Browser lädt `web-index.json`
und die benötigten Katalogkacheln. **Der erste echte Upload nach der Umstellung
löscht vorhandene Serverkopien der beiden Vollindizes.** Externe Direktlinks
auf diese Dateien funktionieren dann nicht mehr. Mit
`make upload ARGS="--dry-run"` lassen sich die geplanten Löschungen vorab prüfen.

Umgekehrt brechen `make build` und `make incremental` bei einem laufenden
Upload desselben Ausgabeordners ab. Der Vollbuild prüft die Sperren vor
dem Sichern der HTML-Seiten und vor dem Löschen der bisherigen Ausgabe.
Die Sperre für den Build bleibt bis zum Ende des Befehls einschließlich
eines optionalen GKZ-Imports bestehen. Bei einem Konflikt den zweiten
Auftrag nach Abschluss des ersten erneut starten. Andere Ausgabeordner
haben eigene Sperren. Die Sperrdateien bleiben nach der Freigabe bestehen.

Nach einem Neubau vergleicht `make upload` Dateiinhalte, damit neue
Zeitstempel keinen erneuten Transfer identischer Dateien auslösen.
Die Optionen [für den Upload](docs/notifications.md#inkrementeller-upload)
umfassen `--quick` für Zeitstempelvergleich und `--stream` für sofortige
Dateiwechsel.

## Prüfung

```sh
cargo test --locked --manifest-path rust/catalogue-geometry/Cargo.toml
FLUSSDIAGRAMME_TEST_RUST_COMMAND="$PWD/rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry" pytest -q
bash scripts/smoke-test-wheel.sh
```

Die Tests verwenden feste Topologie-Erwartungen, konkrete fachliche Assertions
und native Integrationen. Historische Migrationsberichte beschreiben frühere
Zwischenstände und sind keine Anleitung für verfügbare Python-Backends.
