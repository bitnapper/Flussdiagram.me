# Vollständige Website im direkten Rust-Build

Schema 127 ergänzt optional `website` mit `assets_path` und `site_url`.
Der Helfer setzt diese Felder mit `--website`; diese Option impliziert
`--publication` und eingebettete Fluss-SVGs. Ohne die neue Option bleiben
Datenveröffentlichung und regionale Standardaufrufe erhalten.

```sh
PYTHONPATH=src python scripts/prepare-native-river-build.py \
  --pbf-input /daten/region.osm.pbf --river-id Q701512 \
  --output /daten/build --plan /daten/plan.json \
  --areas --waterbodies --website \
  --site-url https://flussdiagram.me/
riverfahrplan-catalogue-geometry --build-rivers < /daten/plan.json
```

`--web-assets /absolute/ressourcen` wählt einen eigenen Ressourcenbestand.
Standard ist der mit dem Python-Paket ausgelieferte Webordner. Der Helfer löst
nur vor dem Auftrag Pfade und Laufzeitkonfiguration auf. Im Rust-Auftrag gibt es
auch für Ressourcen, Objektindex, SEO-Seiten und Sitemaps keine Python-Aufrufe.
Ein installiertes eigenständiges natives Laufzeitprofil bleibt offen.

## Website-Vertrag

Der vorhandene `site/`-Daten-Snapshot wird um alle Webressourcen, 256
Objektindex-Shards, `rivers/ID.html`, `rivers.html`, Sitemap(s) und `robots.txt`
ergänzt. Der gesamte Bestand wird gemeinsam geprüft und ersetzt. Die bestehenden
nativen Objektindex-, SEO-HTML- und Sitemap-Schreiber werden direkt aufgerufen;
ihre öffentlichen Ausgabeformate und separaten Workerprotokolle bleiben erhalten.
Private Objektindex-Caches und temporäre Zwischenbestände werden nicht publiziert.

Ressourcen behalten stabile Dateinamen. Schriftdateien erhalten SHA-256-Versionen
in `app.css`; anschließend werden die Versionen der ausgelieferten CSS-/JS-/SVG-
Dateien in HTML-Referenzen eingesetzt. Die Startseite muss jede dokumentierte
versionierte Ressource genau einmal referenzieren, CSS jede dokumentierte
Schrift genau einmal. Zusätzliche HTML-Seiten werden ebenfalls versioniert.
Die bisherigen Regeln für optionale Referenzen auf rechtlichen Seiten gelten
weiter. Die drei SEO-Vorlagen werden auf die konfigurierte öffentliche Basis-URL
umgestellt; die Seitensortierung nutzt den Unicode-Casefold-Vertrag des Plans.

Der Ressourcenpfad muss absolut sein. Dateien und Verzeichnisse dürfen keine
Symlinks oder Spezialdateien sein; Tiefe und Anzahl sind begrenzt. Ressourcen mit
reservierten generierten Namen werden abgewiesen. Die öffentliche URL muss eine
absolute HTTP(S)-Basis ohne Query/Fragment und mit abschließendem Slash sein;
der Helfer normalisiert den Slash. Unterpfade und explizite Ports sind möglich.
`website` ohne `publication` wird vor dem Anlegen der Ausgabe abgewiesen.

Anpassungen an `config.js`, Impressum, Datenschutz und sonstigen Ressourcen
gehören in den gewählten Quellordner. Rust übernimmt diesen expliziten Bestand;
`site/` ist der vollständig vom Build verwaltete Zielbestand. Änderungen dort
werden beim nächsten Austausch durch den gewählten Quellbestand ersetzt.

## Cache, Fehler und Ressourcen

Die Site-Signatur bindet sämtliche Ressourceninhalte und die öffentliche URL;
der absolute Quellpfad gehört nicht zur Inhaltsidentität. Ein verschobener,
inhaltlich gleicher Ressourcenordner bleibt ein Treffer. Änderungen an Assets
oder URL invalidieren den Site-Snapshot und lassen passende Fluss-/Wasserflächen-
Checkpoints unverändert. Auch bei Treffern werden die Quellen und sämtliche
publizierten Dateien geprüft. Ein kaputter Objektindex, eine fehlende SEO-Seite
oder ein beschädigtes Asset erzwingen den vollständigen Site-Neubau.

Die [bestehende Wiederherstellung](native-global-publication.md) gilt für den
kompletten Webbestand. Fehler beim Kopieren, Versionieren oder in einem der
Schreiber bewahren den vorherigen Site-Snapshot. Neu bestätigte Flussdateien
bleiben als Checkpoints erhalten; durch Verzeichnisaustausch statt Inhaltsänderung
bleiben die Hardlinks des vorherigen Snapshots auf ihren bisherigen Dateien.
Exit 1 bestätigt keinen vollständigen Auftrag. Auswahlwechsel und das Abschalten
der Website entfernen alte generierte Dateien mit dem nächsten Snapshot.

Die Ressourcen-Planschätzung zählt zum gemeinsamen Retained-Budget. Dateigrenzen
werden bei Quellen und finalen Ausgaben geprüft; die vorhandenen Serializer
begrenzen zusätzlich ihre aggregierten Ausgaben. Diese Schätzungen und Grenzen
sind keine harte RSS-Grenze für temporäre Allokationen.
`publication.website` meldet `enabled`, `asset_versions`, `seo_records`,
`object_records` und `object_shards`. Ein vollständiger Site-Treffer überspringt
Objektindex, Versionierung, SEO und Sitemaps gemeinsam.

## Abnahme und verbleibender Abschluss

Die Integration vergleicht vollständige Websites mit der unabhängigen bisherigen
Python-Aufbereitung. Weitere Prüfungen betreffen Q-/R-/W-Identitäten, leere und
teilweise erfolgreiche Auswahl, Wasserflächen, eigene URLs, Assetänderungen,
Cachetreffer, Reparatur, fehlerhafte Vorlagen, Symlinks und den Erhalt eines alten
Snapshots nach neu bestätigtem Flusscheckpoint. Ein Python-Kommandowächter prüft
den direkten Ausführungsweg.

Ein installiertes natives Laufzeitprofil, die Einbindung in den regionalen
Standardaufruf und die abschließende regionale Abnahme bleiben offen. Es gibt
keine automatische Produktionsumschaltung und keine Portierung sämtlicher
Python-Helfer. Aus funktionaler Dateiparität folgt kein allgemeiner Performance-
oder RSS-Gewinn.
