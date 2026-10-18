# Renderplan und vollständiges SVG gemeinsam erzeugen

Schema 94 des bestehenden `--river-svg-document`-Aufrufs liefert den nativen
Renderplan und das daraus erzeugte vollständige SVG gemeinsam. Der produktive
Rust- und Compare-Pfad benötigt dadurch nur einen Planaufbau und einen
Worker-Aufruf pro Dokument. Das Modell, Layout und die Optionen werden nur
einmal paketiert und übertragen.

Python verwendet für den zurückgegebenen Plan denselben strikten Validator und
denselben Decoder wie für eigenständige Renderpläne. Die vollständige SVG wird
anschließend wie bisher gegen Modellidentität, Optionen, Dimensionen, XML,
Elemente, Koordinaten und Ebenenreihenfolge geprüft. Compare prüft weiterhin den
nativen Plan gegen Python und das vollständige SVG bytegenau gegen Python.
Fehler vor dem Schreiben erhalten vorhandene Dateien. Diese Änderung führt
keine neue atomare SVG-Veröffentlichung ein.

Eigenständige Renderplanaufrufe bleiben verfügbar, einschließlich nativer
Interpolation zusätzlicher y-Abfragen. Schema 1 des Dokumentschreibers mit
`document`, `branches` und `terminals` bleibt direkt verwendbar. Schema 94 ist
auf vollständige Dokumente beschränkt. Stylesheet-Dateien und Optionen liest
weiterhin Python; das Modell wird für diesen Aufruf weiterhin übertragen.

Ein neu gebauter Worker mit Schema 94 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
