# Python-Abbau nach Sicherung des letzten reinen Python-Stands

## Historisches Release zuerst

Der Elterncommit des ersten Rust-Commits
`d4786c1dbbc4ea9b1de895413a1c7a4ee26599af` ist
`dc3cc4814c7e32c5b2695951b39b25b1f2554c31`. Dessen rekursiver Git-Baum
enthält keine `.rs`-Datei; der folgende Commit führt
`rust/catalogue-geometry/src/main.rs` ein.

Mit einer bereits angemeldeten GitHub CLI lässt sich das erste Release anlegen:

```sh
gh release create v1.0.0 \
  --repo bitnapper/osm-river-fahrplan \
  --target dc3cc4814c7e32c5b2695951b39b25b1f2554c31 \
  --title '1.0.0 – Letzter reiner Python-Stand' \
  --notes 'Historischer Stand unmittelbar vor Einführung der ersten Rust-Datei. Unveränderter Quellstand dc3cc4814c7e32c5b2695951b39b25b1f2554c31. Dient als Referenz und Rückfallstand für die anschließende Rust-Migration. Keine neu gebauten Binärpakete.'
```

Vorher sicherstellen, dass ein eventuell inzwischen vorhandener Tag `v1.0.0`
auf diesen Commit zeigt. Bestehende Tags oder Releases nicht überschreiben.
Das Release ist durch diese Dokumentation noch nicht angelegt.

## Entkopplung und Entfernung

Der JSON-Lader liegt jetzt in `model_io.py`; die Wikidata-Werkzeuge importieren
ihn direkt. `pipeline.py` exportiert ihn vorläufig weiter, damit bestehende
Aufrufer während der Bereinigung funktionieren. Importtests sperren den alten
Build-Pfad und dessen Geometrie-Abhängigkeiten ausdrücklich.

Nach dem Release sind noch folgende Schritte erforderlich:

1. Übrige CLI-Einstiege und Hilfsfunktionen von den alten Python-Berechnungen
   trennen. Insbesondere Online-/Overpass-Eingaben und bestehende JSON-Eingaben
   müssen über einen nachgewiesenen Rust-Pfad weiter funktionieren.
2. Python-Berechnungsimplementierungen für Graph/Hydrologie, GeoJSON/SVG und
   regionale Publikation zusammen mit ihren Backend-Umschaltern entfernen,
   sobald deren produktive Aufrufer ausschließlich Rust verwenden.
3. Python-Vergleichstests durch feste Referenzfälle und native Vertragstests
   ersetzen. Nicht lediglich Tests löschen, um die Suite wieder grün zu machen.
4. Paketabhängigkeiten, CLI-Hilfe, Build-/Upload-Skripte und Dokumentation
   bereinigen; anschließend Installation, CLI und einen realen Regionalbuild
   prüfen.

Python bleibt für Wikidata-/Netzwerkwerkzeuge, geeignete Verwaltungshelfer,
neutrale JSON-Datenmodelle und Tests erhalten. Die bloße Existenz einer
Rust-Implementierung beweist nicht, dass ein Python-Modul ohne Ersatz seiner
noch verwendeten Hilfsfunktionen gelöscht werden kann.
