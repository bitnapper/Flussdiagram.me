# SVG-Dateien direkt aus gehaltenen Batch-Modellen

Schema 96 (`model_svg_file`) verwendet das fertige native Modell aus dem
gehaltenen Batch-Ergebnis. Der vollständige Modellinhalt wird für diese
SVG-Anfrage nicht erneut übertragen. Python bestimmt die Abfragekilometer und
liefert Layout, Optionen, Stylesheet, Objektidentitätstoken und temporären
Ausgabepfad.

Rust stellt dieselbe Renderdarstellung her wie der freie SVG-Adapter:
Q-/R-/W-Identitäten, dezimale OSM-Kennungen, Hauptlauf-Untergrundabschnitte und
die Ausblendung von Altwasser-Passagen sowie entsprechenden Quell-/Mündungsflächen.
Ganzzahlige Kennungen werden verlustfrei in Dezimaltext umgewandelt; bereits
als Dezimaltext gespeicherte große Kennungen bleiben erhalten. Gleitkomma-
und boolesche Kennungen werden vor dem Schreiben abgelehnt.
Die Token bewahren mehrfach referenzierte Ereignis- und Passageobjekte unabhängig
von deren OSM-Kennung. Ihre Anzahl und kanonische Referenzform werden geprüft.
Der Aufruf prüft Modellbesitz und Flusskennung über dieselbe Publikationsgrenze
wie QA, Metadaten und GeoJSON und verändert weder Handles noch Budget.

Planer, vollständiger Dokumentschreiber, begrenzter SVG-Dateileser und atomare
Veröffentlichung werden gemeinsam mit Schema 95 verwendet. Python validiert
weiterhin den Plan und das vollständige Dokument; Compare prüft beides gegen
Python. Fehler erhalten vorhandene Dateien und räumen das Staging auf. Ein
Dateilimitfehler lässt eine erfolgreich antwortende Session benutzbar.

Der native Website-Batch verwendet Schema 96 automatisch. Direkte Schema-1-,
94- und 95-Aufrufe sowie eigenständige Renderpläne bleiben verfügbar. Ein
gehaltenes Modell benötigt seine vom Aufrufer besessene Worker-Session; es gibt
keinen stillen Fallback. Das Modell für andere Python-Ausgabeadapter wird
weiterhin gelesen. Der vollständige Graph bleibt bis zum Drop im Worker;
logische Budgetbuchung und vollständig native Publikation bleiben eigene Themen.
Layout, Stylesheet, Kilometerabfragen und die vollständige Planantwort werden
weiterhin übertragen. Ein neu gebauter Worker mit Schema 96 ist nötig:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
