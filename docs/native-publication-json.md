# Kompakter Transport für die native JSON-Publikation

Dieser Nachweis beschreibt den Schritt aus #448. Der aktuelle Publikationspfad
verwendet anschließend [JSON-Text ohne Typbaum](native-json-text.md); Schema 83
bleibt verfügbar.

Das Profil der Niedersachsen-Publikation zeigt einen großen Aufwand im
geordneten JSON-Dateischreiber: rund 11 von 14 profilierten Sekunden der
Wasserflächen-Publikation betreffen die zehn JSON-Schreiboperationen.
Für jedes Skalar wurde bisher ein Transportobjekt wie
`{"type":"float","value":51.3}` erzeugt. Insbesondere der vollständige
Gewässerkatalog wird dadurch vor dem Schreiben erheblich vergrößert.

## Geänderte Übergabe, gleicher Schreiber

`write_json(..., backend="rust"|"compare")` verwendet jetzt ein kompaktes
internes Format mit Schema 83 und Workeroperation `--compact-ordered-json`.
Beispielsweise wird derselbe Float als `{"f":51.3}` transportiert. Die
Marker sind `n` (Null), `b` (Bool), `i` (Ganzzahl als Dezimalzeichenkette),
`f` (Float), `s` (String), `a` (Array) und `o` (geordnete Objektpaare).
Null ist als Einheitsvariante der String `"n"`; ein wirklicher String
`"n"` wird als `{"s":"n"}` übertragen.

Rust deserialisiert dieses Format direkt in den bestehenden `Ordered`-Baum.
Dessen Zahlendarstellung, Schlüsselreihenfolge, UTF-8-/Escape-Behandlung und
Dateischreiber bleiben dieselben. Ganzzahlen bleiben beliebig groß, Floats
werden nicht mit Ganzzahlen vermischt und negative Null bleibt erhalten.
Auch nichtstringige, von Python-JSON unterstützte Objektschlüssel behalten
ihre bisherige Darstellung. Der alte Schema-52-Einstieg `--ordered-json`
und `ordered(value)` mit seiner bisherigen Standardausgabe bleiben verfügbar.

Die Python-Funktionen zur Dateipublikation bleiben unverändert bedienbar.
Der Worker muss nach dem Update neu gebaut werden:

```sh
cargo build --release --manifest-path rust/catalogue-geometry/Cargo.toml
```

Der Standardbackend Python bleibt unverändert. Native Ausgaben werden
weiterhin über `staged_artifact` geprüft und erst danach veröffentlicht.
Ungültige Eingaben, Protokollfehler, falsche Rückmeldungen und verspätete
Fehler erhalten die zuvor veröffentlichte Datei. Ein alter Worker lehnt die
neue Operation ab; es gibt keinen stillen Rückfall auf Python.

## Wasserflächen-Anfrage begrenzen

Die native Wasserflächen-Vorbereitung erhält nur die Katalogeinträge der
erfolgreich veröffentlichten Flüsse mit vorhandener Geometrie. Genau diese
Auswahl wurde zuvor erst nach Übertragung im Rust-Worker getroffen. Die
Reihenfolge und die Priorität von `river_id` vor `wikidata_id` bleiben
erhalten. Andere Katalogeinträge und der für die Website veröffentlichte
vollständige Katalog werden nicht verändert. Die native Ergebnisprüfung
und der Vergleich mit dem Python-Referenzplan bleiben aktiv.

Beim vorhandenen Niedersachsen-Artefakt mit 12.089 Katalogeinträgen beträgt
der typisierte JSON-Wert bisher 95.567.149 Byte, jetzt 40.722.310 Byte
(rund 57 % weniger). Der Katalogteil der Wasserflächen-Anfrage schrumpft
von 22.895.729 Byte für 12.085 Flusseinträge auf 132.283 Byte für drei
ausgewählte Flüsse (rund 99 %).
Das sind Größen der jeweiligen Transportwerte, keine Messung des gesamten
RSS oder des vollständigen Anfrageframes.

## Prüfung

472 gezielte Python-Tests und 47 Rust-Tests bestehen, ebenso rustfmt und
All-target-Clippy mit `-D warnings`. Die Tests vergleichen Schema 52 und 83
mit Python-JSON bytegenau, einschließlich großer Ganzzahlen, zufälliger
Gleitkommazahlen, negativer Null, Unicode, Sonderzeichen, geordneter Objekte,
verschiedener Schlüsseltypen und optionalem Zeilenumbruch. Hinzu kommen
Fehlerfälle mit Erhalt vorhandener Dateien, die Wasserflächen-Referenzfälle,
synthetische R-/W-Kennungen und die vollständigen nativen Regional-Fixtures.
Die gesamte Python-Suite wurde nicht erneut ausgeführt. Neue Abhängigkeiten
sind nicht erforderlich.

## Vollständiger Niedersachsen-Vergleich

Vier frische Builds derselben 508-MB-PBF vom 15.10.2026 mit zwei parallelen
Jobs, Metro, Elbe/Oker/Mühlengraben, ohne Wiederverwendung. Reihenfolge:
vorher/nachher/nachher/vorher. Während der akzeptierten Messungen liefen
keine weiteren Builds oder Tests.

| Stand | CLI-Zeit, Lauf 1 / 2 | Wasserflächen-Publikation, Lauf 1 / 2 | Prozessbaum-Peak-RSS, Lauf 1 / 2 |
| --- | ---: | ---: | ---: |
| #447 | 75,10 / 69,50 s | 15,29 / 13,24 s | 4,282 / 4,249 GiB |
| Kompakter Transport | 70,86 / 70,32 s | 11,85 / 11,74 s | 4,228 / 4,223 GiB |

Die Wasserflächen-Publikation sinkt im Mittel von 14,26 auf 11,80 s,
rund 17,3 %. Die gesamte CLI-Zeit sinkt in diesen Läufen im Mittel von
72,30 auf 70,59 s (rund 2,4 %). Der bisherige Stand schwankt um 5,60 s
zwischen den beiden Läufen und sein zweiter Lauf ist schneller als beide
neuen Läufe. Daraus folgt kein stabiler allgemeiner Gewinn für die gesamte
Buildzeit. Die isolierte Größenreduktion und die kürzere Publikationsphase
sind deutlicher als der Gesamtzeitunterschied.

Alle Läufe rendern drei Diagramme fehlerfrei, ohne Wiederverwendung oder
Speicherschutzabbruch. Regionalworker und zwei Flussworker werden jeweils
gleichzeitig beobachtet. Alle 475 veröffentlichten Dateien sind zwischen
allen vier Builds bytegleich, ebenso die fachlichen Berichtsfelder.
Zeit-/Buildberichte und Render-Cachezustände sind vom Dateivergleich
ausgenommen; Backendfingerabdrücke und langsamste Phase samt Zeit sind
vom Berichtvergleich ausgenommen. Zur gesicherten Python-Referenz stimmen
474 Dateien überein; allein das inzwischen in `main` aktualisierte Impressum
unterscheidet sich. Alle vier neuen Ausgaben verwenden denselben aktuellen
Impressumsstand.

Drei Diagramme sind keine Abnahme aller Kataloggewässer oder ein allgemeiner
Skalierungsnachweis. RSS wird alle 50 ms über den gesamten Prozessbaum
abgetastet; gemeinsame Seiten können mehrfach zählen und kurze Spitzen
fehlen. Die vorhandenen Grenzen für Anfragen und geschätzte gehaltene Daten
bleiben bestehen; kleinere Transportwerte sind keine feste RSS-Grenze.

Hashes, vollständige Messwerte, Profil, Transportgrößen und Sampler stehen
im [Nachweis](migration-proofs/niedersachsen-native-publication-json-20261017.json).
