# Native Auswahl von Quell- und Mündungsflächen

`find_source_waterbody` und `find_mouth_waterbody` können die Flächenauswahl in Rust ausführen. `backend="python"` bleibt Standard und expliziter Fallback. `rust` verwendet ausschließlich die native Auswahl; `compare` verlangt dieselbe Auswahl, dieselben vollständigen `MouthReceiver`-Werte und dieselbe geordnete Quellflächen-Kandidatenliste. `build_river_model` und der Referenzprüfer wählen beide Funktionen gemeinsam über `waterbodies_backend` beziehungsweise `--waterbodies-backend`. Der Regional-Build wird nicht umgeschaltet.

## Vertrag und erhaltene Unterschiede

Der Worker-Modus `--terminal-waterbodies` erhält Schema 19 mit `mode` (`source` oder `mouth`), Endknoten-ID, sortierten eindeutigen Haupt-Way-IDs, ursprünglichen Koordinaten, Way-Knotenfolgen, Objekt-Tags und geordneten Relationsmitgliedern. Es werden keine vorbereiteten Ringe, Flächenkandidaten oder geometrischen Treffer übertragen. Die Antwort verwendet Schema 1 mit geordneten Kandidaten aus Objektart, OSM-ID, Name, Wasser-/Feuchtgebietsart, leerer Uferseite und Wikidata-ID. Der Adapter rekonstruiert `MouthReceiver` mit unveränderten Standardwerten für die übrigen Anschlussfelder; der erste Kandidat ist die Auswahl.

Rust übernimmt die fachliche Zulassung, das Zusammensetzen der Ringe, Rand-/Punktlageprüfung, Mitglieds-Way-Unterdrückung und Rangfolge. Die Regeln dieser Grenze unterscheiden sich sowohl untereinander als auch von der Durchflussgeometrie:

| Regel | Quellfläche | Mündungsfläche |
| --- | --- | --- |
| Arten | Wasser und Feuchtgebiet; keine Fluss-/Kanalflächen oder Flussuferflächen | Stehendes Wasser; zusätzlich keine linearen Wasserwegtypen |
| Relationskontakt | Quellknoten in beliebigem Way-Mitglied genügt, auch bei unbekannter Rolle oder unvollständigen Ringen | Vollständige geschlossene Außen- und Innengeometrie erforderlich; alleiniger Mitgliedskontakt genügt nicht |
| Relation ohne Kontakt | Enthalten in einem Außenring und keinem Innenring | Enthalten in einem Außenring und keinem Innenring |
| Rollen für Punktlage | Fehlend, `null` oder leer ist `outer`; unbekannte Rollen und Nicht-Way-Mitglieder ignoriert | Dieselben Rollen für Punktlage; fehlende Referenz eines berücksichtigten Way-Mitglieds verhindert die Vollständigkeit |
| Unterdrückte Mitglieds-Ways | Alle Way-Mitglieder einer tatsächlich angenommenen Relation | Außen-/Innen-Way-Mitglieder jeder zulässigen Wasserrelation, auch wenn deren Geometrie unvollständig ist oder der Punkt außerhalb liegt |
| Einzel-Way | Mindestens vier IDs, identisch geschlossene End-IDs, kein Haupt-Way; direkter Quellknotenanschluss genügt. Bei Punktlage werden fehlende Koordinaten wie bisher herausgefiltert | Mindestens vier IDs, identisch geschlossene End-IDs und alle Koordinaten vorhanden; Punktlage erforderlich |
| Rangfolge | Name vorhanden, Wikidata vorhanden, Relation vor Way, numerische OSM-ID | Relation vor Way, Name vorhanden, numerische OSM-ID |

Der Ringaufbau erhält Mitgliedsreihenfolge und Duplikate. Fragmente werden an ihrem Anfang oder umgekehrt an ihrem Ende angeschlossen; der erste passende verbleibende Way gewinnt. Nur vollständig vorhandene, über Knoten-IDs geschlossene Relationsringe werden ausgewertet. Für die Mündung muss die Zahl der zusammengesetzten Ringsegmente zusätzlich der Zahl aller berücksichtigten Mitgliedssegmente entsprechen, für beide Rollen getrennt.

Die eigene Punktlageprüfung erhält den bisherigen Strahltest und `_point_on_segment` mit absoluter Toleranz `1e-12`. Außenränder sind enthalten; Innenränder verhindern die reine Flächenenthaltung. Direkter Quellknotenanschluss bleibt davon unabhängig. Rust verwendet hier keine GEOS-Polygonisierung, Geometriereparatur oder räumliche Näherung. Selbst das bestehende Vergleichsverhalten bei Überlauf von Zwischenrechnungen mit extremen endlichen Eingabekoordinaten bleibt erhalten. Es ist kein neues Validitätskriterium für OSM-Flächen.

Unbekannte Felder, Protokollversionen, Modi, doppelte Objekt-IDs, nicht endliche Eingabekoordinaten, fehlender Endknoten und unsortierte/doppelte Haupt-Way-IDs werden abgelehnt. Der Adapter prüft exakte Antwortfelder, echte Integer-IDs, bekannte Identitäten, fachliche Zulassung, Tagherkunft, leere Uferseite, Eindeutigkeit und Reihenfolge. Native Fehler oder Vergleichsabweichungen bleiben Fehler und verändern keine Eingabedaten; es gibt keinen versteckten Backendwechsel.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare --polygons-backend compare \
  --waterbodies-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin ausschließlich mit Python aufgezeichnet werden. Lokale Abnahme am 12.10.2026: 2.004 Python-Tests einschließlich 274 neuer Tests, 17 Rust-Tests, rustfmt, Clippy mit Warnungen als Fehler und Wheel-Installation erfolgreich. 52 Flächenfälle werden für beide Endpunkte in Rust und im Vergleichsmodus geprüft. 100 reproduzierbar variierte Flächenlayouts mit geänderter Objektordnung bleiben gleich. Gesperrte Python-Ring-, Punktlage- und Auswahlfunktionen belegen die native Ausführung, auch innerhalb eines vollständigen Modells. Defekte Protokolle, unzulässige Kandidaten, verlorene Auswahlen und Installationsfehler werden separat geprüft.

Acht eingefrorene vollständige Modelle bleiben in jeweils drei Läufen mit allen bisherigen nativen Stufen und mit allen Vergleichsstufen unverändert. Vier tatsächlich kodierte PBFs prüfen Quell-Ways, umgekehrte Relationsfragmente, Feuchtgebiete und direkten Innenringkontakt, jeweils mit einer Mündungsfläche und vollständigem Modellvergleich. Der Feuchtgebietsfall ergänzt den Testimport ausdrücklich um `w/natural=wetland`, weil reine Feuchtgebiete vom bisherigen Regionalfilter nicht importiert werden. Der Produktionsfilter wird hier nicht geändert. Eingabe-/Quellhashes, Workerhash und Laufberichte stehen im [Nachweisbericht](migration-proofs/terminal-waterbodies-reference-20261012.json). Die native CI prüft Python 3.10, 3.12 und 3.14.

## Verbleibende Grenzen

Die Übergangsschnittstelle überträgt pro Endpunkt noch einen vollständigen Datensatz. Dies ist ein Paritätsnachweis, keine Beschleunigungszusage oder produktive Build-Integration. Der spätere gemeinsame native Datensatz soll diese Übergaben ersetzen.

Die [benannten Quellzusammenflüsse und Quellbeschreibung](source-classification-migration.md) sind inzwischen separat nativ nachgewiesen. Die [lineare Mündungsgewässerwahl samt Uferseite und Quellfortsetzung](endpoint-connections-migration.md) ist ebenfalls separat nachgewiesen. Auch die [Quelldonor-Auswahl bei Transfers](transfer-donor-migration.md) ist separat nachgewiesen. Terminalkontext-Überschreibungen, `AreaIndex`, vorbereitete Durchflusskandidaten und die finale Modellzusammensetzung bleiben Python. Die nachgelagerte Quellflächen-Ausnahme der Durchflusserkennung verwendet die unveränderte ausgewählte Objektidentität. Als nächste fachliche Grenze folgt die Terminalkontext-Zuordnung von Quell- und Mündungsbeschreibungen.
