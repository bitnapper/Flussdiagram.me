# Vollständige native Datensatzgrenze

Der eigenständige Katalog kann aus osmium-gefilterten PBF-Streams nativ gebaut werden. Die Hydrologie braucht zusätzlich Node-Tags, sämtliche geladenen Objekte und ihre bisherige Einfügereihenfolge. Der neue experimentelle Datensatzpfad belegt diese Grenze, ohne den Regional-Build umzustellen.

## Erhaltene Informationen und Reihenfolge

Der Importkern wird mit dem Katalog geteilt. Der Katalogpfad behält sein sparsames Koordinatenmodell; nur der vollständige Datensatzpfad speichert Node-Tags und Objektordnungen zusätzlich. Alle geladenen Node-, Way- und Relations-Tags bleiben erhalten, auch unbekannte Schlüssel, Unicode und nicht aktive Objekte. Ways behalten ihre Node-Reihenfolge; Relationen behalten alle Mitglieder einschließlich Typ, ID und Rolle in derselben Reihenfolge.

Jeder spätere PBF ersetzt ein vorhandenes Objekt vollständig wie `OsmDataset.merge_dataset`. Weggefallene Tags verschwinden. Bereits vorhandene IDs behalten jedoch ihre erste Position im jeweiligen Objektdictionary; neue IDs werden angehängt. Innerhalb einer einzelnen osmium-Ausgabe gilt wie beim XML-Importer: wiederholte Node-/Way-Tags werden zusammengeführt, leere wiederholte Way-Geometrien behalten die zuvor geladene Node-Liste, Relationen ersetzen Tags und Mitglieder. Diese Regeln sind voneinander getrennt.

**Keine globale Sortierung nach OSM-ID:** Der Python-Graph wird in Way-Einfügereihenfolge aufgebaut. Bei gleichen Bewertungen oder gleich langen Pfaden können diese Reihenfolgen die Auswahl beeinflussen. Deshalb behalten auch die exportierten Objektarrays die Referenzreihenfolge. Tag-Dictionaries haben keine semantische Schlüsselreihenfolge. IDs bleiben Integer, Koordinaten entsprechen exakt der bestehenden osmium-XML/Decimal-Referenz im 10⁻⁷-Grad-Raster. Fehlende referenzierte Objekte bleiben fehlend; sie werden nicht ergänzt oder umsortiert.

Der Nachweis umfasst die Felder des bisherigen `OsmDataset`. OSM-Bearbeitungsmetadaten wie Version, Changeset, Benutzer und Timestamp speichert dieses Modell nicht; der neue Nachweis behauptet keine Erhaltung dieser zusätzlichen PBF-Metadaten. Für bestehende Versionserfassung außerhalb dieses Modells ändert sich nichts.

## Internes Vergleichsprotokoll

Das Rust-Binary bietet ausschließlich für den Nachweis `--pbf-dataset-output NEUE_DATEI`. Die JSON-Anfrage hat Schema 5:

```json
{
  "schema_version": 5,
  "paths": ["/absolute/path/input.osm.pbf"],
  "osmium_command": "osmium",
  "filters": ["w/waterway", "r/type=waterway"]
}
```

Die tatsächlichen Vergleichstests nutzen unveränderte `REGIONAL_FILTER_EXPRESSIONS` beziehungsweise separat `BOUNDARY_FILTER_EXPRESSIONS`. Es gibt keinen neuen nativen Selektionsalgorithmus; osmium übernimmt weiterhin Filter und referenzierte Objekte. Anders als der Katalogimport benötigt der Datensatzimport keine Unicode-Casefold-Konfiguration, weil er keine Namen normalisiert oder Gruppen bildet.

Die Antwort bestätigt `schema_version: 1`, `bytes` und `dataset_counts` für Nodes, Ways und Relationen. Die neue Datei hat Schema 1 und drei Objektarrays:

| Array | Objektfelder |
| --- | --- |
| `nodes` | `id`, `lon`, `lat`, `tags` |
| `ways` | `id`, `nodes`, `tags` |
| `relations` | `id`, `tags`, `members` |

Mitglieder enthalten `type`, `ref` und `role`. Leere Tag-Dictionaries werden ausdrücklich als `{}` ausgegeben. Der Python-Adapter `write_pbf_rust_dataset` ist ein interner Vergleichshelfer: Er validiert die Bestätigung und veröffentlicht erst nach erfolgreichem Import/Export. Bestehende Ausgaben werden abgelehnt. Timeout oder Abbruch beenden die Prozessgruppe einschließlich osmium; temporäre Dateien werden entfernt. Der Katalogadapter nutzt dieselbe Prozessverwaltung.

## Nachweis und Grenzen

Die Tests erzeugen kleine echte PBFs aus den bestehenden Referenzfällen. Die vollständigen Datensätze werden ohne numerische Toleranz verglichen; Objectarrays und Mitglieder werden nicht sortiert. Für Testfluss, Seitenarme, Rhume/Rhumekanal, Mühlengraben und Fälle mit großen IDs/fehlenden Nodes werden anschließend Graph und Hydrologie mit denselben Daten aufgebaut. Der Vergleich prüft exakt Node-Einfügereihenfolge, Kanten, Richtungsstimmen, Hauptpfad, Quelle/Mündung, Entfernungen, Nebenarme und Ereignisse. Weitere Fälle prüfen zwei überlappende Extrakte in beiden Reihenfolgen einschließlich entfallener Node-Tags, neue niedrigere IDs, unterirdische Ways, Luftschacht-Tags, Rollen und eine separate Schutzgebietsrelation. Fehler, bestehende Dateien und Timeout mit Kindprozess sind abgedeckt.

Die JSON-Datei ist ein **Nachweisartefakt**, keine produktive Übergabe an Python. Große Datensätze vollständig als JSON zu exportieren und wieder einzulesen kann erheblich Zeit und Speicher kosten. Es gibt keine neue Build-Option, keine Website-Datei und keinen automatisch erzeugten Großdatenexport. Die lokale Testabnahme und CI ersetzen noch keinen Nachweis auf vollständigen DACH-Daten und keinen Leistungsnachweis des vollständigen Datensatzpfads. Die bisherigen DACH-Speicherwerte gelten für den Katalogpfad, der keine Node-Tags oder zusätzlichen Objektordnungen hält.

Die [native Graphkonstruktion](graph-migration.md) nutzt diesen vollständigen Datensatz nun direkt im selben Rust-Prozess. Kanten, Haupt-Way-Zuordnung und Richtungsstimmen werden gegen die eingefrorenen Referenzen und echte PBFs geprüft. Die [native Hauptauswahl](main-path-migration.md) ergänzt einen separaten Komponentenvergleich mit vorläufigem NetworkX-Ordnungsadapter; die übrige Hydrologie bleibt Python. Eine produktive Integration mit Python-Fallback wird erst separat nachgewiesen; die JSON-Datei ist dafür keine vorausgesetzte Transportlösung.
