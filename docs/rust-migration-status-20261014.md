# Wiederaufnahmestand vom 14. Oktober 2026

## Geprüfter Ausgangspunkt

GitHub `main`: `258a9d593ea9dcc5e46a59d059002e7cf6b5ff71` (Merge #404).
Alle fünf Jobs des Push-Laufs 38414028830 sind erfolgreich; lokal bestehen
3.486 Tests mit aktiviertem Rust-Worker. Rote frühere PR-Läufe sind damit kein
Beleg für einen defekten aktuellen main. Die früher gemeldete Schlussfolgerung
war zu weitgehend.

## Wiederherstellung und Fortsetzung

Die offenen PRs #405 bis #417 enthalten die weiteren Modell-, QA-, Metadaten-,
GeoJSON- und Manifeststufen. #418 war nur ein Recovery-Patch. Seine Implementierung
ist wiederhergestellt: Commit `0d07e720a92990a8397589d4a0cc4c3ba7f5e1bc`, Tree
`0332db8f5866325e18698fe3f0b7560a5b1eb9a8`. Native Dateischreiber veröffentlichen
erst nach Antwortprüfung und optionalem Bytevergleich atomar. Ausfälle erhalten
vorherige Dateien. Vollsuite: 4.629 Tests, Rust: 32, frisch gebauter Worker:
247 gezielte Exporttests. CI führt die gesamte Suite statt einer Dateiliste aus.

Die nächste Änderung `codex/native-pipeline-selection` baut auf #418 auf.
Sie ergänzt gemeinsame Modell-Backend-Auswahl, Weitergabe an beide Regional-
Workerpfade, Cache-Fingerprints einschließlich Worker-/Runtimeinhalt und den
Backendnachweis im Bericht/Renderzustand. Native Adapter erhalten jetzt auch
verschachtelte Feldreihenfolge für bytegleiche Dateien. Vollsuite: 4.667 Tests.
Sie ist eine ausdrückliche Entwicklungsoption; Python bleibt Standard.

## CI-Blocker

Der erneut gestartete #417-Lauf 38391030249 und der eigene #418-Lauf 38517946347
scheitern vor dem ersten ausgeführten Schritt. Job-Logs sind nicht abrufbar;
`BlobNotFound` bei älteren Läufen. Die konkrete externe Ursache ist unbekannt.
Keinen roten Lauf als erfolgreiche Testabnahme darstellen oder darauf mergen.
Die neuesten Head-SHAs und deren Push- und PR-Läufe direkt prüfen; die spezielle
Commit-Workflow-Funktion liefert nur PR-Ereignisse, nicht alle Push-Läufe.

## Verbleibende Umsetzung

1. RiverModel-Serializer nativ übernehmen, einschließlich geordneter freier
   Metadaten/Diagnosen, Zahlenformatierung und atomarer Veröffentlichung.
2. Katalog-Webindex und Kacheln sowie verbundene stehende Gewässer übernehmen.
   See-Anschlussrollen, Objektidentitäten und radiale Darstellung erhalten.
3. Gemeinsamen Renderplan und SVG/Layout-Stufen portieren; alle Layouts, Hell/Dunkel,
   Labelkollisionen, Kilometer und Links visuell an realen Regressionen prüfen.
4. Persistente native Modell-/PBF-Orchestrierung ohne vollständige JSON-Datensatz-
   Rückübertragung entwickeln; Ressourcenlimits, Workerabbruch und Cache erhalten.
5. Restliche Regional-, Metadaten-, QA-, Einzugsgebiets- und Wikidata-CLI-Arbeit
   abschließen; aktuelle PBFs, Gesamtbuild-Zeit/RAM und Installationswege abnehmen.

Die vollständige Python-Ablösung ist noch nicht fertig. Der ursprüngliche Plan
und seine Paritäts-/Fallback-/Performancekriterien gelten weiter. Der frühere
Recovery-Patch bleibt in der Git-Historie, sein Quelltext ist jetzt ausführbar.
