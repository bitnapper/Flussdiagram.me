# Fingerprints für Knoten ohne Tags

Der native Fluss-Fingerprint serialisiert die ausgewählten Objekte in ihrer
bestehenden Reihenfolge und bildet darüber einen SHA256-Hash. Der häufige
Knoten ohne Tags und ohne gespeicherte Tag-Reihenfolge hat die feste Form:

```text
["node",ID,LON_BITS,LAT_BITS,null,null]
```

Mit abschließendem Zeilenumbruch passt dieser Record auch bei i64::MIN und
zwei maximalen u64-Werten in 82 Bytes. Der neue Pfad schreibt diese Form in
einen festen Stack-Puffer. Die Integerdarstellung liefert weiterhin der
CompactFormatter von serde_json. SHA256 verarbeitet den vollständigen Record
einschließlich Zeilenumbruch in einem Aufruf.

Nur zwei tatsächlich fehlende Werte aktivieren diesen Pfad. Vorhandene leere
Tags oder eine vorhandene leere Tag-Reihenfolge bleiben eigene Datensätze und
werden wie bisher serialisiert. Alle anderen Records verwenden ebenfalls den
bestehenden Serializer.

Der resultierende Fingerprint, sein native-river-v3-Marker und das Cacheformat
bleiben identisch. Es werden keine zusätzlichen Abhängigkeiten, dauerhaft
gespeicherten Records oder Objektdigest-Caches eingeführt.

## Validierung

Die Regressionstests vergleichen Records für Integer-Grenzwerte, positive und
negative Null, Unendlichkeits- und NaN-Bitmuster mit dem bisherigen Serializer.
Sie prüfen vollständige Fluss-Fingerprints bei unterschiedlichen Tag-Anteilen,
Auswahlreihenfolgen und vorhandenen/fehlenden Tag-Reihenfolgen.
Fehlende Tags, leere Tags und eine leere gespeicherte Tag-Reihenfolge müssen
weiterhin unterschiedliche Fingerprints ergeben.

Ein zusätzlicher fester Referenzdigest stammt aus einem unabhängigen
Python-Encoder für vier JSON-Records mit negativem Null-Koordinatenwert,
Weg, Relation und Link. Er bindet den vorhandenen Bytevertrag zusätzlich
an einen konstanten Erwartungswert.

## Lokaler Vergleich

Release-Benchmark mit Rust 1.99.1 am 8. November 2026. Verglichen wird jeweils
der vollständige native_river-Aufruf mit dem bisherigen Verfahren, nicht nur
der einzelne optimierte Record.

Die Auswahl enthält je 32 Knoten einen Weg mit 32 Knotenreferenzen, acht
Relationen sowie Tags, nicht kanonische Tag-Reihenfolgen und Links.
Die Knotenauswahl ist umgekehrt sortiert. Vor jeder Messreihe wird die
Identität der vollständigen Fingerprints geprüft. Alt/neu und neu/alt
wechseln sich ab. Drei Prozesse mit je sieben Messpaaren liefern 21 Paare
pro Fall; ein Messblock verarbeitet über wiederholte Fingerprints etwa
eine Million Knoten.

| Ausgewählte Knoten | Getaggte Knoten | Median Zeitquotient neu/alt | Kürzere Laufzeit |
|---:|---|---:|---:|
| 1.024 | jeder 101. | 0,9125 | 8,8 % |
| 8.192 | jeder 101. | 0,9133 | 8,7 % |
| 65.536 | jeder 101. | 0,9103 | 9,0 % |
| 8.192 | alle | 0,9951 | 0,5 % |

Die letzte Zeile ist ein Kontrollfall ohne Nutzung des neuen Pfades und liegt
nahe Gleichstand. Einzelne Messpaare streuen; angegeben ist der Median ihrer
gepaarten Zeitquotienten.

```sh
cargo test --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml \
  compare_native_fingerprints -- --ignored --nocapture
```

## Erwartung für DACH

Der letzte warme DACH-Lauf benötigte 75,70 s für die Quell-Fingerprints.
Bei gleicher relativer Beschleunigung entspräche die lokale Messung etwa
6,6–6,8 s Ersparnis in diesem Block. Das ist eine bedingte Hochrechnung,
kein gemessener DACH-Gewinn. Andere Tag-Anteile und Speicherzugriffskosten
können den relativen Gewinn verändern.

Die bestehende Bindung an den Worker-Inhalt invalidiert nach dem Neubau
weiterhin einmalig alte Caches, obwohl die Recorddarstellung unverändert
bleibt. Der nächste DACH-Vergleich kann deshalb mit weiteren Änderungen
gebündelt werden.
