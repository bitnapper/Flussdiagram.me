# Installierbarer nativer Einstieg mit eingebettetem Profil

`riverfahrplan-catalogue-geometry --native-build` bereitet seinen Schema-127-Plan
selbst vor und führt ihn anschließend direkt aus. Regeln, Unicode-Casefold,
Whitespace, kompensierter Summier-/Ordnungsvertrag, drei Layouts und SVG-CSS sind im Binary
enthalten. Der produktive Einstieg benötigt weder Python noch den Quellbaum.
Die bestehende regionale Python-CLI und der explizite `--build-rivers`-Planaufruf
bleiben erhalten.

## Installation und Hostkonfiguration

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
sh scripts/install-native-runtime.sh /absolute/prefix \
  rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry
```

Der Installer kopiert nur das Binary. osmium, GEOS und PROJ werden mit den
zugehörigen nativen Abhängigkeiten auf dem Ausführungshost installiert. Ihre
absoluten Bibliothekspfade und exakten Versionen stehen in einer separaten
Hostkonfiguration; das portable Profil enthält keine Python-Paketpfade.
Beispiel mit Platzhaltern, die auf den eigenen Host angepasst werden müssen:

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
/absolute/prefix/bin/riverfahrplan-catalogue-geometry --native-build \
  --runtime-config /absolute/runtime.json \
  --pbf-input /absolute/region.osm.pbf --river-id Q701512 \
  --osmium-command /absolute/osmium --output /absolute/new-build \
  --areas --waterbodies --publication
```

PBFs und Gewässer-IDs sind wiederholbar. `--workers`, `--batch-size`,
`--native-cache-mib`, `--file-limit-mib`, `--layout-preset metro|compact|wide`
und `--vertical-scale uniform|proportional` entsprechen dem bisherigen
Vorbereitungshelfer. Die Standardwerte sind zwei Threads, vier Modelle,
6144 MiB Retained-Budget und 512 MiB pro Datei. `--incremental` verwendet den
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
`src/riverfahrplan/resources/web` vollständig in ein eigenes Installations- oder
Konfigurationsverzeichnis kopiert werden. Anpassungen an Impressum, Datenschutz
und `config.js` gehören in diesen expliziten Ressourcenbestand.

Die automatische regionale Auswahl und die Einbindung in den bisherigen
regionalen Standardaufruf bleiben anschließende Integration. Die abschließende
regionale Abnahme und ein kontrollierter Gesamtzeit-/Speichervergleich bleiben
erforderlich.
