# Gehaltene GEOS-Gebietsindizes

Fortsetzung: Der [direkte PBF-Gebietsimport](native-pbf-area-index.md) ersetzt
im nativen Regional-CLI inzwischen die hier gemessene Python-Quellübergabe.
Die folgenden Messwerte beschreiben den vorangegangenen Schema-101-Schritt.

Bei einer aufrufereigenen `RustWorkerSession` erstellt `NativeAreaIndex` nun
mit Schema 101 (`area_index`) einen nativen Index. Die Schema-44-Quelldaten
werden einmal übertragen und ihre GEOS-Polygone einmal zusammengesetzt.
Schema 102 (`area_query`) überträgt anschließend nur Indexschlüssel, Modus und
Koordinaten. Schnittlängen, Randtreffer, Löcher, Kategorien, Sortierung und die
Referenzprüfung verwenden dieselben Regeln wie der freie Schema-44-Adapter.
Dieser bleibt für eigenständige Prozessaufrufe verfügbar. Bei
`--model-backend native` wird die Gebietszuordnung nun standardmäßig mit Rust
ausgeführt; der bisherige Python-Modellpfad behält Python-Gebiete als Standard.
`--areas-backend python|rust|compare` kann die Auswahl ausdrücklich überschreiben.
Der aufgelöste Backendwert geht in Cache-Fingerprints ein.

Der Index besitzt einen eigenen Ausführungsthread. Er erzeugt, verwendet und
zerstört den GEOS-Kontext und alle daran gebundenen Polygone auf diesem Thread.
Nur eigene Eingabedaten, Koordinaten und JSON-Ergebnisse überqueren die
Threadgrenze. Es gibt keine Lebensdauer-Casts oder neuen `unsafe`-Blöcke.
Nach der Konstruktion werden die nativen Rohdaten und die Python-Geometrie-
Pakete freigegeben; Python behält die für Antwortprüfungen nötigen Tag-Snapshots
und die öffentlichen Gebietsdatensätze. Compare behält zusätzlich seine
Python-Geometriereferenz. Ergebnisobjektidentitäten bleiben erhalten.

Das gemeinsame Workerbudget reserviert vor Threadstart und GEOS-Aufbau
**2 MiB plus das 16-Fache der serialisierten Anfragegröße**. Diese konservative
logische Schätzung wird neben JSON-, Datensatz- und Regionalindexbuchungen bei
allen Zulassungen sowie parallelen Modell-Lanes berücksichtigt. Sie ist keine
Messung oder harte Obergrenze für GEOS-Allokationen oder Prozess-RSS.
Statistiken melden `retained_area_indices` und
`retained_area_index_estimated_bytes`. Frische Schlüssel sind erforderlich;
JSON, Datensätze und Batch-Ziele können einen Gebietsindex nicht überschreiben.
Fehlerhafte Initialisierung veröffentlicht weder Handle noch Budgetbuchung.

`close()` und der Kontextmanager entfernen nur den eigenen Schlüssel. Der
Worker wartet vor der Bestätigung des Drops auf die Thread-/GEOS-Freigabe.
Die Regionalpipeline schließt den Index in `finally`, auch bei fehlgeschlagener
Gebietsveröffentlichung. Beim normalen Workerende werden verbleibende Indizes
ebenfalls zerstört. Der Python-Destruktor versucht die Freigabe bestmöglich;
explizites Schließen ist für längere aufrufereigene Sessions vorzuziehen.
Native Region und Batch-Modelle werden weiterhin vor der Gebietsstufe freigegeben.

Die Gebietsabfragen, Koordinatenbildung und globale Orchestrierung bleiben in
Python. Für die endgültigen Tests werden weiterhin alle Flussdateien gelesen;
die Schema-99/100-Dateiansicht und blockweise Hashkontrolle bleiben bestehen.
Der Index verwendet die bisherigen Polygon-/Bounding-Box-Prüfungen; ein neuer
STRtree ist nicht Teil dieses Schritts. Worker für Schema 101/102 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

## Reale Abnahme vom 18. Oktober 2026

Zwei frische Builds derselben gepinnten Niedersachsen-PBF verwenden dasselbe
neue Release-Binary für Elbe, Oker, Mühlengraben, Ise, Ilmenau, Böhme, Innerste
und Leine: Batchgröße vier, zwei Modellthreads, ein Python-Buildjob, keine
parallelen Tests oder Compiler. Die Referenz wählt ausdrücklich
`--areas-backend python` und bildet damit den bisherigen Standard des nativen
Regionalbuilds ab. Der neue Lauf wählt `--areas-backend rust` und verwendet den
gehaltenen Index. Der Python-Pfad hielt seine Polygone bereits in Python; die
neue Stufe verlagert Geometrieaufbau und Abfragen in den Worker.

| Vollständiger Regionalbuild | Bisherige Python-Gebiete | Gehaltene Rust-Gebiete |
| --- | ---: | ---: |
| Gebiets-Deskriptoren einschließlich Indexaufbau | 758 | 758 |
| Native Gebiets-RPCs einschließlich Drop | 0 | 759 |
| Vollständige Geometriepakete zum Worker | 0 | 1 |
| Native Gebiets-Anfrageframes | 0 Byte | 81.447.536 Byte |
| Native Gebiets-Antwortframes | 0 Byte | 582.069 Byte |
| CLI-Wallzeit | 152,990 s | 151,168 s |
| Gesamte Gebiets-Nachbearbeitung | 3,360 s | 8,711 s |
| Abgetasteter Prozessbaum-RSS-Peak | 4,104 GiB | 4,346 GiB |
| Maximal gleichzeitig gehaltene GEOS-Kontextthreads | 0 | 1 |
| Öffentliche Dateien | 608 | 608 |

Alle **608 öffentlichen Dateien** sind zwischen beiden
Läufen und gegenüber der vorherigen Schema-99/100-Abnahme bytegleich. Die
**758** Gebiets-Deskriptoren stimmen in Reihenfolge, Flusskennung, Modus und
Koordinatenzahl überein: ein Indexaufbau, acht Hauptpfadabfragen und 749
Zweigpunktabfragen. Der Rust-Pfad überträgt die Quelle einmal; danach folgen
757 Koordinatenabfragen und ein expliziter Drop. Der bisherige Python-Pfad
hatte keinen nativen Gebiets-IPC. Seine Ablösung ist daher **keine Senkung des
End-to-End-IPC**; die Tabelle weist den neu hinzugekommenen Verkehr aus.
Andere IPC-Aufrufe, darunter Dateiansichten, SVG und GeoJSON, sind ausgeschlossen.

Die Gebietsphase ist in diesem Messpaar mit Rust länger: **3,360 → 8,711 s**.
Der native Erstellungsframe überträgt einmal **80.831.999 Byte**
Quelle aus Python. Deren direkte native Bereitstellung ist damit ein weiterer
Portierungs-/Optimierungsschritt; aus der ähnlichen CLI-Gesamtzeit wird keine
Beschleunigung abgeleitet.

Die Buildberichte sind nach Entfernung lediglich von `slowest_phase` und der
beabsichtigten Auswahl `backends.components.areas` gleich. Die tatsächlichen
Backendwerte sind separat im Nachweis festgehalten. Beide Läufe veröffentlichen
acht Flüsse ohne Cachetreffer, Batchfehler, Speicherwächter-Eingriff oder
Stagingreste. Je ein Rust-Prozess, vier Modellthreadstarts und maximal zwei
Modellworker; der zusätzliche Gebiets-Kontextthread entsteht erst nach der
Modellphase. Nach Drop sind Threadzahl, gehaltene Gebietsindizes und gebuchte
Gebietsbytes null. Nach dem Build bleibt kein Worker übrig.

Die native Messinstrumentierung hält eine Quellsnapshot-Referenz und wenige
Abfragekoordinaten bis zum Laufende, um den folgenden begrenzten Vergleich
reproduzierbar zu erzeugen. Der CLI-Zeitwert enthält dessen Dateiablage. Die
Produktivimplementierung gibt das Rohpaket nach dem Aufbau frei. Das Messpaar
belegt keine allgemeine Geschwindigkeits- oder Speicherverbesserung; RSS wird
alle 50 ms abgetastet und kann gemeinsame Seiten mehrfach zählen. Geprüft sind
primäre SVGs, nicht optionale zusätzliche Standalone-SVGs, der ganze Katalog
oder Deutschland.

### Begrenzter Vergleich der beiden nativen Protokollpfade

Aus dem vollständigen Rust-Lauf stammen derselbe echte Grenzdatensatz sowie
eine Hauptpfad- und eine Zweigpunktabfrage. Je eine frische Worker-Session
führt Indexaufbau und diese beiden Abfragen aus. Der freie Schema-44-Pfad
überträgt und montiert dabei dreimal die vollständige Geometrie. Der gehaltene
Schema-101/102-Pfad erstellt sie einmal und schließt den Index nach den beiden
Abfragen. Alle drei Ergebnisdatensätze stimmen überein; danach sind sämtliche
Budgetwerte wieder auf dem Ausgangsstand.

| Begrenzter nativer Vergleich | Schema 44 | Schema 101/102 |
| --- | ---: | ---: |
| Geometriepakete | 3 | 1 |
| RPCs einschließlich Drop | 4 | 5 |
| Anfrageframes | 242.656.939 Byte | 80.993.345 Byte |
| Beide Richtungen zusammen | 243.010.161 Byte | 81.346.725 Byte |

Die Anfrageframes dieses **begrenzten nativen Vergleichs** sinken um
**66,622 %**, sein Verkehr beider Richtungen um
**66,525 %**. Enthalten sind Quelldaten, Koordinaten,
Schlüssel, Hüllen, Zeilenenden, Ergebnisse und Drop. Diese Prozentwerte gelten
**nicht für den gesamten Build oder alle 758 Gebietsaufrufe**. Eine begonnene
vollständige Schema-44-Wiederholungsmessung wurde wegen der hohen Kosten der
758 Polygonmontagen beendet und wird nicht als Vergleichsergebnis ausgewertet.
Es werden daraus keine Gesamtbytes oder Beschleunigungen hochgerechnet.

Validierung: **875 verschiedene Python-Prüffälle**
(426 gezielt, 449 weitere),
**64 Rust-Tests**, Formatprüfung und Clippy `--all-targets -- -D warnings`
bestanden. Neue Fälle vergleichen sämtliche Gebietsreferenzfälle in gehaltenen
Sessions mit Rust und Compare. Sie prüfen einmalige Übertragung, Snapshot nach
Datenmutation, Feldreihenfolge, Backendauswahl/CLI-Validierung, Threadfreigabe,
Budgetgrenzen, Typ-/Schlüsselkollisionen, erhaltene fremde Schlüssel bei
Initfehlern, manipulierte Antworten, Fehler-Cleanup und parallele Modell-Lanes.
Threadprüfungen berücksichtigen PID-Namensräume. Die vollständige Python-Suite
wurde nicht ausgeführt. Der
[maschinenlesbare Nachweis](migration-proofs/niedersachsen-native-retained-area-index-20261018.json)
enthält Quell-/Binary-/PBF-Hashes, Messskripte, tatsächliche Frames,
Abfragedeskriptoren, Probe-Hashwerte, Thread-/Close-Prüfungen und Artefakthashes.
