# Installierbarer nativer Einstieg mit eingebettetem Profil

`flussdiagramme-catalogue-geometry --native-build` bereitet seinen Schema-127-Plan
selbst vor und führt ihn anschließend direkt aus. Regeln, Unicode-Casefold,
Whitespace, kompensierter Summier-/Ordnungsvertrag, drei Layouts und SVG-CSS sind im Binary
enthalten. Der produktive Einstieg benötigt weder Python noch den Quellbaum.
Die bestehende regionale Python-CLI und der explizite `--build-rivers`-Planaufruf
bleiben erhalten.

## Installation und Hostkonfiguration

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
sh scripts/install-native-runtime.sh /absolute/prefix \
  rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Der Installer kopiert nur das Binary. osmium, GEOS und PROJ werden mit den
zugehörigen nativen Abhängigkeiten auf dem Ausführungshost installiert. Ihre
absoluten Bibliothekspfade und exakten Versionen stehen in einer separaten
Hostkonfiguration; das portable Profil enthält keine Python-Paketpfade.
`make build` und `make incremental` erzeugen ein fehlendes Profil automatisch
vor dem Cleanup. Standard ist `config/native-runtime.json`; `BUILD_RUNTIME_CONFIG`
oder `--runtime-config` wählen einen anderen Pfad. Die Erkennung bevorzugt
Systembibliotheken und kann auf die Bibliotheken aus Shapely und PyProj in
der verwendeten Python-Umgebung zurückgreifen. Vorhandene Profile werden
weiterverwendet. Wer den Rust-Worker direkt aufruft, kann das Profil vorab mit
`PYTHONPATH=src python3 scripts/create-native-runtime-config.py config/native-runtime.json`
anlegen und über `--runtime-config` übergeben.

Beispiel mit Platzhaltern:

```json
{
  "schema_version": 1,
  "geos_library": "/absolute/native/libgeos_c.so",
  "geos_version": "EXACT_GEOS_CAPI_VERSION",
  "proj_library": "/absolute/native/libproj.so",
  "proj_version": "EXACT_PROJ_VERSION"
}
```

Rust kanonisiert die Bibliothekspfade und prüft die ausgewählten ABIs und
Versionen mit den bestehenden GEOS-/PROJ-Wrappern vor dem Anlegen eines Plans
oder Ausgabeordners. Es gibt keine Python-Bibliotheksauflösung, keine automatische
Auswahl eines zufälligen Wheel-Bestands und keinen stillen Versionsrückfall.
Die Konfiguration ist auf 64 KiB begrenzt und weist unbekannte Felder ab.
Ein eigenes plattformübergreifendes Paket für osmium/GEOS/PROJ wird hier nicht
bereitgestellt. Insbesondere ist dies noch keine FreeBSD-Betriebsabnahme.

## Aufruf

```sh
/absolute/prefix/bin/flussdiagramme-catalogue-geometry --native-build \
  --runtime-config /absolute/runtime.json \
  --pbf-input /absolute/region.osm.pbf --river-id Q701512 \
  --osmium-command /absolute/osmium --output /absolute/new-build \
  --areas --waterbodies --publication
```

PBFs und Gewässer-IDs sind wiederholbar. `--workers`, `--batch-size`,
`--native-cache-mib`, `--file-limit-mib`, `--layout-preset metro|compact|wide`
und `--vertical-scale uniform|proportional` entsprechen dem bisherigen
Vorbereitungshelfer. Die Standardwerte sind zwei Threads, vier Modelle,
6144 MiB Retained-Budget und 512 MiB pro Einzeldatei. Bei einer
Veröffentlichung gelten standardmäßig 8192 MiB jeweils für `catalogue.geojson`,
`manifest.json`, `waterbodies/index.json` und die Summe aller erzeugten HTML-Seiten.
`--publication-limit-mib` ändert diese Grenze. Für die HTML-Summe gilt
eine Obergrenze von 8192 MiB. Wer im direkten Rust-Aufruf ausdrücklich
`--file-limit-mib` setzt, behält ohne `--publication-limit-mib` die bisherige
Dateigrenze auch für Katalog, Stillgewässerindex und Manifest sowie die bisherige
HTML-Summe von 512 MiB. Der regionale Python-Aufruf über Make hält dagegen
beide Grenzen unabhängig. Auch bei explizitem `--file-limit-mib` bleibt dort
das Veröffentlichungslimit ohne weitere Angaben bei 8192 MiB.

`--incremental` verwendet den
bestehenden nativen Besitz-, Cache- und Wiederaufnahmevertrag. Exit 2 meldet
fehlgeschlagene Gewässer bei ansonsten abgeschlossenem Auftrag, Exit 1 einen
fatalen Fehler. Bibliotheksprüfungen und Planvalidierung liegen vor der
Ausgabeveröffentlichung.

Mit zusätzlichem `--plan /absolute/plan.json` wird nur der validierte Plan
vorbereitet. Er kann über `--build-rivers < plan.json` ausgeführt werden. Ein
vorhandener Plan wird nicht überschrieben; sein Inhalt bleibt hostgebunden,
während das eingebettete Standardprofil portabel ist. Die Profilversion wird
über den Binary-Inhalt und damit die bestehende Cachebindung abgesichert.

## Referenz und Abschlussgrenze

`rust/catalogue-geometry/native-defaults.json` ist die eingecheckte Quelle des
kompilierten Profils. `scripts/export-native-defaults.py` regeneriert sie bewusst
als Entwicklungs-/Paketierungshelfer aus der unabhängigen Python-Referenz.
Der portable Vertrag verwendet ausdrücklich kompensierte Summierung, auch wenn
der Entwicklungshelfer unter Python 3.10/3.11 läuft. Eine andere Summierstrategie
kann weiterhin über einen expliziten Schema-127-Plan gewählt werden.
Ein Test vergleicht das gesamte Profil; weitere Tests vergleichen alle Layouts,
Skalen und den Publikationsmodus mit dem bisherigen Python-Plan. Der installierte
Produktionsaufruf startet diesen Exporter nie. Regeländerungen erfordern eine
bewusste Regeneration und einen neuen Binary-Build.

Der native Einstieg unterstützt auch `--website --web-assets /absolute/web`
und optional `--site-url https://example.org/sub/`. `--website` impliziert
`--publication` und eingebettete SVGs. Ressourcen- und URL-Optionen ohne
Website-Modus werden abgewiesen. Der Installer kopiert nur das Binary; die
statischen Webressourcen werden separat an den gewählten Ressourcenpfad
übertragen. Beispielsweise kann der mitgelieferte Ordner
`src/flussdiagramme/resources/web` vollständig in ein eigenes Installations- oder
Konfigurationsverzeichnis kopiert werden. Anpassungen an Impressum, Datenschutz
und `config.js` gehören in diesen expliziten Ressourcenbestand.

Die [automatische regionale Auswahl](native-regional-selection.md) ergänzt
`--all-rivers`, eine optionale `--region-bbox` und explizite Ausschlüsse.
Der [regionale Standardaufruf](native-regional-cli.md) unterstützt inzwischen
einen expliziten Rust-Modus mit Review-State und automatischer Threadwahl. Die abschließende
regionale Abnahme und ein kontrollierter Gesamtzeit-/Speichervergleich bleiben
erforderlich.

## Abnahme vom 21. Oktober 2026

Der mit aktuellem `main` zusammengeführte Implementierungsstand
`ba590ba7e31a8ecf814d7ad1ee968a0bc3d80d17` besteht 12.777 Python-Tests,
91 Rust-Tests, rustfmt, Clippy und den Wheel-Smoke-Test. Die 271 gezielten
Tests enthalten 37 neue Fälle für Profil, Optionen, Hostbindungen, Installation
und Website-Aufruf. Ein Installationstest verwendet separat kopierte native
Bibliotheken, ein fremdes Arbeitsverzeichnis und gesperrte Python-Aufrufe.
Der [Validierungsnachweis](migration-proofs/native-runtime-profile-validation-20261021.json)
enthält Versionen, Logs, Binary-Prüfsumme und 489 verifizierte Quell-/Test-Blobs.

Die [reale Abnahme](migration-proofs/native-runtime-profile-20261021.json)
verwendet den fixierten Niedersachsen-PBF vom 15. Oktober 2026
(508.022.013 Bytes, SHA-256 im Nachweis), das installierte Release-Binary,
explizite GEOS-/PROJ-Bindungen und separat installierte Webressourcen.
Planerzeugung und Build laufen außerhalb des Repositorys mit gesperrtem
Python-PATH; Python orchestriert ausschließlich die Abnahme.

| Lauf | Native Prozesszeit | Öffentliche Dateien |
| --- | ---: | ---: |
| Neuaufbau | 74,978 s | 1.056 bytegleich |
| Vollständiger Cache-Treffer | 12,775 s | 1.056 bytegleich |
| Reparatur des beschädigten Website-Index | 16,918 s | 1.056 bytegleich |

Die Ausgabe umfasst 32 Fließgewässer, 120 Stillgewässer, 161 Kacheln,
256 Objektindex-Shards und 152 SEO-Objektseiten. Alle drei nativ erzeugten
Pläne entsprechen der Python-Referenz; QA-Ergebnisse bleiben gleich und alle
Retained-Zähler werden freigegeben. Cache- und Reparaturlauf verwenden jeweils
alle 32 Kern-Ergebnisse erneut. Der Dateivergleich bindet an die bestehende
Website-Abnahme vom 20. Oktober samt deren unabhängiger Python-Referenz;
eine neue vollständige Python-Referenz wurde hier nicht berechnet.
Die Zeiten sind einzelne Funktionsläufe und kein allgemeiner Performance-
oder Speichervergleich. Die Abnahme erfolgte unter Linux; FreeBSD wurde
damit nicht geprüft.
