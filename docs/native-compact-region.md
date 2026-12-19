# Begrenzte Python-Datenhaltung im nativen Regionalmodus

Aktueller Zusatz: Mit expliziter nativer Strukturprüfung kann nun auch die
anfängliche vollständige Python-OSM-Region entfallen:
[native Regionalvorbereitung](native-regional-preparation.md). Die folgenden
Messungen und Lebenszyklusangaben dokumentieren den ursprünglichen #442-Modus
mit standardmäßiger Python-Strukturprüfung.

Der native Regional-CLI-Modus benötigt die vollständige Python-Region jetzt
nur noch vorübergehend für Katalog, strukturelle QA und die bestehenden
Way-Identitäten. Danach werden deren Node-, Way- und Relations-Dictionaries
vor dem ersten Flussjob geleert. Die native Region samt Auswahlindex bleibt
für Flussmodelle und gezielte Adapterabfragen erhalten.

Die bestehenden CLI-Optionen reichen aus:

```sh
PYTHONPATH=src python -c 'from flussdiagramme.regional import main; raise SystemExit(main())' \
  --pbf-input niedersachsen.osm.pbf --output dist-native \
  --model-backend native --regional-backend native --jobs 1 \
  --native-cache-mib 6144 \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

## Datensatzbesitz und Übergaben

Die CLI übergibt im nativen Regionalmodus `dataset=None` und dieselben PBF-Pfade.
Der Session-Wrapper lädt und besitzt die temporäre Python-Region. Diesen Weg
kann auch `build_regional_site(None, ..., native_region_pbf_paths=[...],
osmium_command=..., regional_backend="native", model_backend="native",
jobs=1, rust_command=...)` verwenden. Ein ausdrücklich übergebener
`OsmDataset` bleibt unverändert und wird weiterhin vom Aufrufer gehalten.
Eine fremde Worker-Session und ihre anderen Handles bleiben ebenfalls erhalten.

Nach der Freigabe lädt der Treiber für den jeweiligen Fluss geordnete
OSM-Adapterrecords aus Rust, in Paketen von höchstens 4096 Objekten pro
Objektart. Diese Python-Teilmengen dienen den bisherigen Fingerprints,
QA-/Metadaten- und Exportadaptern. Die Hydrologie verwendet weiterhin ihre
direkt gehaltene native Teilmenge ohne Python-OSM-Import.

Die native Tag-Map ist kanonisch sortiert. Um den bisherigen Bytevertrag für
Metadaten zu erhalten, speichert der Treiber ausschließlich abweichende
Tag-Schlüsselfolgen, ohne die vollständigen OSM-Objekte oder Tag-Werte zu halten.
Diese Reihenfolgen werden beim Export der Teilmengen wiederhergestellt.

Neue lesende Worker-APIs:

- `dataset_records`: angeforderte Nodes, Ways und Relationen in Anfragefolge;
  unbekannte und doppelte IDs werden abgelehnt. Das Ergebnis ist Overpass-JSON.
  Die Treiberintegration begrenzt die Anfragen auf Pakete von 4096 Objekten.
- `dataset_publication_select`: konservative Wasserflächen-Kandidaten sowie
  gemeinsame Fluss-Ways und zusätzliche Hauptpfadknoten für die Nachbereitung.
  Ungültige Bounds werden abgelehnt; die Ausgabe folgt der Quellreihenfolge.

## Konservative Nachbereitung

Für erfolgreich gebaute Flüsse werden deren Katalog-Bounds und Way-IDs sowie
die Hauptpfadknoten aus den fertigen Modellen verwendet. Eine Wasserfläche
bleibt Kandidat, wenn ihr vollständiger Umriss ein solches Envelope berührt.
Die bestehende präzise Geometrie-/Kontaktprüfung entscheidet anschließend über
die Veröffentlichung. Vollständige nichtendliche Kandidaten bleiben zur
Erhaltung der bisherigen Diagnosen enthalten.

Die Metadaten aller stehenden Multipolygon-Kandidaten bleiben erhalten, auch
für entfernte oder unvollständige Relationen. Damit bleiben ihre Mitglied-Ways
als eigenständige Flächen unterdrückt. Geometrie-Ways und Koordinaten werden
für relevante Kandidaten und gemeinsame Flussknoten geladen. Fehlende Mitglieder
werden nicht durch erfundene Geometrie ersetzt. Die zusätzliche Hauptpfad-
Knotenauswahl erhält die regionale Gebietszuordnung.

Nach Erstellung dieser begrenzten Publikationssicht wird die native Region
samt Index vor der globalen Publikation freigegeben. Der letzte Python-
Flussdatensatz wird zuvor verworfen. Gebietszuordnung, Wasserflächen,
Katalogkacheln und Indexdateien bleiben im bestehenden Ablauf.

## Grenzen und lokale Prüfung

Die vollständige Python-Region wird anfangs weiterhin geladen. Außerdem bleiben
Gebietsgrenzen, Kataloggeometrien, Fingerprint-Digests, Tag-Reihenfolgeausnahmen
und die jeweils benötigten Adapterdaten in Python. Für viele angeforderte Flüsse
oder große überlappende Bounds kann auch die Publikationssicht groß werden.
Dies ist noch kein vollständig nativer Regional-Treiber. Python bleibt Standard;
der damalige native Regionalmodus bleibt seriell. Inzwischen unterstützt er
auch [parallele Flussjobs](native-regional-parallel.md).

381 gezielte Release-Tests bestehen, darunter 37 neue Fälle für Record-Export,
konservative Wasserflächen, leere/fehlgeschlagene Builds, vollständige
Fixture-Ausgaben, Mehrfach-PBFs, Cache und CLI. Die Tests prüfen die Freigabe
vor dem ersten Flussjob und unveränderte Aufruferdaten. Zusätzlich bestehen
40 Rust-Tests, rustfmt und Clippy mit `-D warnings`. Die gesamte Python-Suite
wurde nicht erneut ausgeführt. GitHub-CI ist keine Abschlussbedingung.

## Niedersachsen-Nachweis

Ein frischer Python-Build und der kompakte native CLI-Build verwenden dieselbe
Geofabrik-PBF vom 15.10.2026. Beide verarbeiten Elbe, Oker und Mühlengraben mit
Metro-Layout, einem Job, drei neu gebauten Diagrammen, keiner Wiederverwendung
und keinem Fehler. Der vollständige Katalog enthält 12.089 Gewässer. Nicht
alle 12.089 Diagramme wurden berechnet.

Alle 475 veröffentlichten Dateien sind bytegleich: Diagramme einschließlich
Gebietszuordnung, Katalog, Manifest, Wasserflächen, Kacheln, Objektindex und
Webdateien. Build-/Zeitberichte und Backend-Cachezustände sind vom Bytevergleich
ausgenommen. Deren fachliche Felder für Zusammenfassung, QA, Flüsse, Auswahl
und verbundene Wasserflächen stimmen semantisch überein.

Die frühe Freigabe ist vor dem ersten Flussjob protokolliert. Die spätere
Publikationssicht enthält 291.325 Nodes, 19.265 Ways und 1.558 Relationen.
Die ursprüngliche Region aus derselben Eingabe enthält 2.967.300 Nodes,
432.634 Ways und 8.516 Relationen. Die Nachbereitung erhält somit die
gezielten Adapterdaten statt der vollständigen Region.

| Frischer Einzellauf | CLI-Zeit | Abgetastete Prozessbaum-RSS |
| --- | ---: | ---: |
| Python | 92,49 s | 4,06 GiB |
| Kompakte native Region und Modelle | 125,12 s | 4,68 GiB |

Die native Spitze entsteht jetzt während Eingabe und Katalogvorbereitung.
Während Flussjobs/Adapterauswahl beträgt die abgetastete Spitze 4,06 GiB,
während globaler Publikation 4,52 GiB. Die vorherige native Variante wurde
mit 136,14 s und 6,56 GiB gemessen. Dies sind einzelne Läufe, kein wechselnder
wiederholter Versionsvergleich. Ein allgemeiner Zeit-/RAM-Gewinn ist damit
nicht nachgewiesen; der frische Python-Lauf bleibt günstiger.

Während der akzeptierten Läufe liefen keine anderen Builds oder Tests.
50-ms-Prozessbaum-RSS umfasst die CLI und Rust/osmium-Hilfsprozesse; geteilte
Seiten können mehrfach zählen, kurze Spitzen können fehlen. Beide Läufe
enden ohne Speicherschutzabbruch. Eingabe-, Quell-, Worker- und Artefakthashes,
Phasenwerte und Nachbereitungsgrößen stehen im
[Nachweis](migration-proofs/niedersachsen-compact-region-20261016.json).

Als nächster Schritt bleiben die anfangs noch notwendige vollständige
Python-Vorbereitung für Katalog/QA und die parallele Koordination offen.

Die explizite native Strukturprüfung kann inzwischen direkt die gehaltene
Region verwenden, ohne deren Python-OSM-Records erneut zu übertragen:
[gehaltene Strukturprüfung](native-retained-structural-qa.md).
