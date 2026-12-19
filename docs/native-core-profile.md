# Profil des nativen Kerns: frische und inkrementelle Builds

Erster geschlossener Arbeitsschritt nach der
[Zielpräzisierung](rust-core-roadmap.md) vom 19. Oktober 2026. Dieser PR ändert
keinen produktiven Algorithmus und verspricht keine neue Beschleunigung. Er
misst den bereits gemergten nativen Ablauf und begründet die nächste Kernarbeit.
Webressourcen-Kopieren/Versionieren bleibt zurückgestellt.

## Verfahren und Reproduktion

`scripts/profile-native-core.py` bleibt bewusst ein Python-Werkzeug. Es verwendet
die vorhandene Lauf-/RSS-Instrumentierung und erfasst zusätzlich sämtliche
expliziten `RustWorkerSession.operation`-Aufrufe mit Dauer, Request-/Response-Bytes,
Operation und gegebenenfalls Fehler. Direkte Startup-/Shutdown-Exchanges können
außerhalb dieser Zählung liegen. RPC-Zeit enthält Rust-Rechnung, Transport und
JSON-Encode/Decode und ist keine Messung reiner Python-CPU.

Eine feste 32er-Auswahl ergänzt die acht bisherigen Paritätsanker um Q-/R-/W-
Kennungen und Flüsse/Kanäle/Bäche/sonstige Wasserwege. Sie wird deterministisch
stratifiziert aus dem nativen Katalog gewählt, zuerst große, dann mittlere/kleine
Geometrien je Klasse. Vorhandene unvollständige Geometrien bleiben enthalten; Katalogeinträge ganz
ohne Liniengeometrie sind nicht wählbar. Zusätzlich werden die bereits explizit
im Projekt zurückgestellten Kennungen mit Angabe ausgeschlossen.
Die [Auswahl](migration-proofs/native-core-selection-20261019.json) nennt Namen,
Größen, Auswahlgrund, PBF- und Workerhash. Dies ist keine statistisch repräsentative
Stichprobe aller Gewässer und keine vollständige Harz-/Deutschland-Abnahme.

```sh
PYTHONPATH=src python scripts/profile-native-core.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --rust-command /path/to/flussdiagramme-catalogue-geometry \
  --osmium-command /path/to/osmium \
  --create-selection /tmp/core-selection.json --count 32

PYTHONPATH=src python scripts/profile-native-core.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --rust-command /path/to/flussdiagramme-catalogue-geometry \
  --osmium-command /path/to/osmium \
  --selection docs/migration-proofs/native-core-selection-20261019.json \
  --work-dir /tmp/new-core-profile \
  --report /tmp/core-profile.json --runs 3 --with-python-profile
```

Jedes der drei Paare beginnt mit einem neuen Ausgabeordner und verwendet ihn
anschließend für `--incremental`. Das betrifft den Ausgabecache; der
Betriebssystem-Dateicache wird nicht geleert. PBF, Auswahl, Parameter, Generator,
Messcode, osmium und Worker sind gebunden. Beide Modi verwenden Metro, einen
Buildjob, native Modell-/Regional-/Gebiets-/Struktur-Backends, Batchgröße vier,
zwei Modellworker und 6.144 MiB logisches Cachebudget. Der separate cProfile-Lauf
verwendet einen weiteren frischen Ausgabeordner und geht nicht in Mediane ein.

Gemessen wird das instrumentierte `regional.main` ohne Python-Start/Imports.
Prüfsummenbildung und Verifikation im äußeren Koordinator gehören nicht zur
CLI-Zeit. RSS ist nominal alle 50 ms die Summe beobachteter Prozessbaum-RSS;
geteilte Seiten können mehrfach zählen. Profiler-/Sampler-Overhead bleibt eine
Grenze. cProfile misst keine Rust-internen CPU-Hotspots; für deren Optimierung ist
bei Bedarf ein nativer Profiler nötig. Kumulative Python-Zeiten sind verschachtelt
und dürfen nicht addiert werden; blockierende Wartezeit ist keine Python-Rechenzeit.

Der [Bericht](migration-proofs/native-core-profile-20261019.json) enthält pro Lauf
Phasen-/Cache-/RPC-Summen und eine verlustfreie Originalmessung als `zlib+base64`
mit SHA-256. Die Daten lassen sich mit `zlib.decompress(base64.b64decode(...))`
rekonstruieren. Das rohe lokale pstats-Format ist für das Lesen des Berichts nicht
nötig; seine wichtigsten Funktionszeilen stehen im JSON.

## Prüfung

60 gezielte Tests bestehen, einschließlich 21 neuer Profilerfälle. Ein echter
kleiner PBF durchläuft frisch, inkrementell und mit cProfile die gesamte native
Pipeline; die öffentlichen Ausgaben sind gleich, der Folgeaufruf verwendet den
Fluss wieder, Worker enden und RPC-Frames werden gemessen. Weitere Prüfungen
sichern deterministische Auswahl, ungültige Eingaben, tatsächliche Framegrößen,
Fehlerweitergabe, Byteparität, Cachetreffer, Worker-/Speicherwächterfehler,
Erhalt bestehender Arbeitsordner, verlustfreie Traces und den Ausschluss der
cProfile-Zeit aus den Medianen. Die bestehenden Benchmark-Tests sind enthalten.

Produktiver Python-/Rust-Code und das Binary bleiben unverändert. Die gesamte
Projekt-Suite wurde für diese Werkzeug-/Dokumentationsänderung nicht erneut
ausgeführt; die letzte vollständige Kernabnahme ist #494 mit 11.988 Python- und
78 Rust-Tests. Diese Prüfungen sind lokale Ergebnisse, keine CI-Behauptung.

## Ergebnisse und nächste Grenze

Alle sieben Builds sind erfolgreich: drei frische, drei inkrementelle und ein
separater cProfile-Build. Alle 32 Gewässer gelingen; alle inkrementellen Läufe
verwenden 32 Ergebnisse wieder. Alle **1.056 öffentlichen Dateihashes** sind über
sämtliche Läufe gleich. Es gibt keine Batchfehler, Speicherwächter-Auslösungen,
Stagingreste oder verbliebenen Worker. Gehaltene Quellen-/Modellzähler sind vor
Manifest und Shutdown null (Budgetkonfiguration ausgenommen). Alle komprimierten
Originaltraces und ihre SHA-256-Werte wurden verlustfrei rückgeprüft.

| Median der drei normalen Läufe | Frischer Ausgabecache | Inkrementell |
| --- | ---: | ---: |
| Instrumentierte CLI-Zeit | 117.305 s | 67.029 s |
| Prozessbaum-RSS-Spitze | 3.699 GiB | 2.842 GiB |
| Python-Datensatzmaterialisierung | 12.225 s | 11.048 s |
| Python-Fingerprintphase | 8.774 s | 8.199 s |
| `dataset_records`-Aufrufe | 412 | 412 |
| `dataset_records`-Rückgaben | 123.241.343 Bytes | 123.241.343 Bytes |

Die beiden Vorbereitungsphasen sind getrennte gemessene Zeitanteile. RPC-Zeit
liegt teilweise innerhalb der Materialisierung und wird nicht nochmals addiert.
Die Datensatzexportsumme umfasst alle gleichnamigen Operationen des Builds,
nicht ausschließlich einen einzelnen Aufrufer. Sie bleibt trotz 32 Cachetreffern
unverändert und bestätigt vermeidbare Arbeit vor der Cacheentscheidung.
Weitere auffällige Übergaben sind `model_qa` mit 37.786.851 Requestbytes in
frischen Builds, die Wasserflächen-Veröffentlichung mit 24.933.002 Requestbytes
und der globale Katalog mit 24.013.734 Responsebytes. Der Modellbatch bleibt ein
wesentlicher nativer Zeitanteil; diese Instrumentierung zerlegt seine CPU-Kosten
nicht. Ein kleineres Protokoll allein wäre kein Nachweis schnellerer Hydrologie.

Der separate cProfile-Lauf dauert 139.033 Sekunden und ist aus den
Medianen ausgeschlossen. Er zeigt viele JSON-Serialisierungen und OSM-Objektaufbau
im Fingerprint-/Materialisierungspfad. Die große Lock-Wartezeit enthält native
Arbeit und Transport und wird ausdrücklich nicht als Python-Rechenengpass bewertet.

## Nächster konkreter Kernschritt

Auswahl/Fingerprint auf der bereits gehaltenen nativen Quelle berechnen und die
Cacheentscheidung **vor** einer Python-Datensatzmaterialisierung ermöglichen.
Bei Cachetreffern sollen weder vollständige Subset-Exports noch Python-Objekte
nötig sein. Bei Misses kann zunächst der noch benötigte Veröffentlichungsadapter
bleiben; anschließend werden QA-/Publikationsaufträge direkt mit der gehaltenen
Quelle verbunden. So entsteht schrittweise der zusammenhängende Rust-Build.

Der nächste PR muss dieselben frischen/inkrementellen Auswahlfälle vergleichen,
die Cachegültigkeit und tatsächlichen Datei-Hashes erhalten, geänderte Eingaben
korrekt invalidieren und Fehler-/Freigabefälle testen. Die gemessenen rund
19.2 Sekunden inkrementeller Vorbereitungsarbeit sind **kein zugesicherter
Zeitgewinn**: native Fingerprintrechnung und Cache-/Dateiprüfung bleiben nötig.
Der tatsächliche Gesamt- und Speichereffekt wird erst nach Umsetzung gemessen.
Die heutigen 117/67 Sekunden sind eine Bestandsaufnahme desselben Codes mit
unterschiedlichem Cachezustand, keine neue Vorher-/Nachher-Optimierung.
