# Native Quelldonor-Auswahl bei Transfers

`terminal_diversion_donor` kann die Auswahl eines speisenden Gewässers aus einem durchgehenden Seitennetz in Rust ausführen. `backend="python"` bleibt Standard und expliziter Fallback. `rust` berechnet die Auswahl im Worker; `compare` verlangt dasselbe ursprüngliche Astobjekt, nicht nur gleiche Feldwerte. `build_river_model` und der Referenzprüfer wählen diese Grenze über `donor_backend` beziehungsweise `--donor-backend`. Der Regional-Build wird nicht umgeschaltet.

## Vertrag und erhaltene Regeln

`--transfer-donor` erhält Schema 23 mit Quell-/Mündungsknoten-ID, unverändertem Flussnamen, Objektart/ID/Name des bereits bestimmten Mündungsgewässers und den benötigten Astmerkmalen. Dazu gehören Asttyp, Relations-ID, Name, Anschlussknoten, Way-Mitgliedschaften, ursprünglicher Pfad und gerichtete Anschlussrollen. Es werden keine vorgefilterten Kandidaten oder fertigen Donorentscheidungen übertragen. Ein vollständiger OSM-Datensatz ist für diese Grenze nicht nötig.

Rust erhält die bisherigen Bedingungen:

- Das Mündungsgewässer ist ein benannter Way; Quelle und Mündung sind unterschiedliche Knoten.
- Der Ast ist `side_stream`, hat eine Relations-ID und einen nicht leeren Namen. Der Name darf weder dem Hauptgewässer noch dem Mündungsgewässer exakt entsprechen. Der Vergleich bleibt case-sensitiv, ohne Casefold, Trimmen oder Unicode-Normalisierung.
- Der Astanschluss liegt an der Mündung, der Wiedereintritt an der Quelle, und seine Way-Menge enthält den bereits ausgewählten Mündungs-Way.
- Der Astpfad ist nicht leer und seine beiden Endknoten sind Quelle und Mündung. Beide geometrischen Pfadreihenfolgen bleiben möglich; die gerichtete Entscheidung kommt aus den Anschlussrollen.
- An der Quelle existiert `outlet`, an der Mündung `inlet`. Zusätzliche oder wiederholte Rollen werden nicht als neues Veto eingeführt; die ursprüngliche Funktion prüft die Existenz dieser beiden Rollen.
- Genau ein Listeneintrag erfüllt die Bedingungen. Bei null oder mehreren Treffern bleibt die Auswahl leer. Auch zwei Verweise auf dasselbe Astobjekt sind zwei Treffer; es wird nicht nach Way-ID, Relations-ID oder gleichen Feldwerten dedupliziert.

Die Antwort verwendet Schema 1 mit den geordneten `candidate_indices` und einem `donor_index` oder `null`. Der Adapter prüft echte Integer-Positionen, Grenzen, Eindeutigkeit, Kandidatenbelege und die Unterscheidung zwischen eindeutigem und mehrdeutigem Ergebnis. Anschließend gibt er `branches[donor_index]` unverändert zurück. So bleiben alle nicht übertragenen Metadaten, Unteräste, Ereignisse und Python-Objektidentität erhalten. Die spätere Astentfernung über `is` funktioniert wie zuvor.

Anschluss-Knotenwerte bewahren die ursprüngliche numerische Gleichheit: `1`, `1.0` und `True` können denselben Endknoten bezeichnen; `"1"` wird nicht in eine numerische ID umgedeutet. Ganzzahlen außerhalb des signed-64-bit-Endpunktbereichs werden als nicht vergleichbarer Zahlentext übertragen, damit ein JSON-Parser sie nicht auf eine benachbarte gültige Endpunkt-ID rundet. Rollen bleiben Strings oder `null`; Array-/Objektwerte als Anschluss-ID werden abgelehnt.

Die vorgelagerte Seitennetz- und Elternflussprüfung bleibt erhalten. Ein dort ausgeschlossener Ast wird nicht erneut erzeugt oder als Donor belegt. Die positive vollständige Testgeometrie verwendet eine Kanalrelation, die nicht in die separate Elternflussprüfung für Fluss-/Bachrelationen fällt.

## Nachweis

```sh
python3 scripts/check-graph-reference.py \
  --check tests/fixtures/graph_reference.json --runs 3 \
  --backend compare --path-backend compare --stem-backend compare \
  --events-backend compare --projection-backend compare \
  --crossings-backend compare --structure-backend compare \
  --dam-backend compare --passages-backend compare --polygons-backend compare \
  --waterbodies-backend compare --sources-backend compare \
  --connections-backend compare --donor-backend compare \
  --rust-command rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry
```

Referenzen dürfen weiterhin nur mit Python aufgezeichnet werden. Lokale Abnahme am 12.10.2026: 2.548 Python-Tests einschließlich 123 neuer Tests, 22 Rust-Tests, rustfmt, Clippy mit Warnungen als Fehler und Wheel-Installation erfolgreich. 39 Donorfälle werden in Rust und im Vergleichsmodus geprüft, einschließlich doppelter Objektverweise, gleicher Feldwerte, Rollen, umgekehrter Pfadfolge, exakter Namensvergleiche und großer IDs. Ein gesperrter Python-Klassifikator belegt die native Auswahl und die Rückgabe desselben Astobjekts samt nicht übertragenen Feldern.

Drei tatsächlich kodierte PBFs prüfen einen ausgewählten Donor, umgekehrte Richtung und gleichen Hauptgewässernamen. Ein vollständiges Modell wird mit gesperrtem Python-Klassifikator geprüft, einschließlich Entfernung des Donorasts aus der gewöhnlichen Astliste. Acht eingefrorene vollständige Modelle bleiben in jeweils drei Läufen mit allen bisherigen nativen und allen Vergleichsstufen unverändert. Der [Nachweisbericht](migration-proofs/transfer-donor-reference-20261012.json) enthält Eingabe-/Quellhashes, Workerhash und Laufdaten. Die native CI prüft Python 3.10, 3.12 und 3.14.

Unbekannte Felder oder Schemata, falsche Endpunkt-ID-/Rollentypen, nicht skalare Anschluss-IDs und ungültige Antwortpositionen werden abgelehnt. Fehler oder Vergleichsabweichungen bleiben Fehler und verändern die Eingaben nicht; es gibt keinen versteckten Backendwechsel.

## Verbleibende Grenzen

Die Stufe verwendet einen eigenen Workeraufruf und überträgt die benötigten Astmerkmale. Das ist ein Paritätsnachweis, keine produktive Build-Integration oder Beschleunigungszusage. Der spätere gemeinsame native Hydrologieprozess soll diese Übergabe ersetzen.

Die Konstruktion der Quelldonor-Beschreibung aus dem ausgewählten Ast, Terminalkontext-Überschreibungen, Seitennetzbildung, geometrische Seitenbestimmung, `AreaIndex`, vorbereitete Durchflusskandidaten und finale Modellzusammensetzung bleiben Python. Als nächste fachliche Grenze folgt die Terminalkontext-Zuordnung von Quell- und Mündungsbeschreibungen.
