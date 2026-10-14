# Wiederaufnahmestand vom 14. Oktober 2026

## Merge-Bereinigung: aktueller Stand

Nur PR #421 gegen `main` ist noch offen. Die PRs #405–#418 sind als durch
#421 ersetzt geschlossen; sämtliche Änderungen und ihre Head-Commits sind
nachweislich im konsolidierten Branch enthalten. Keine Implementierung wird
verworfen. Die alten Branches bleiben vorerst erhalten.

Die Konfliktursache war die abweichende Git-Abstammung von #405: Der richtige
Quellbaum enthielt bereits die inzwischen gemergten Änderungen, während die
Historie noch am früheren main hing. Ein regulärer Merge-Commit verbindet
jetzt den vollständigen Branch mit main, ohne Force-Push oder Reset:
`5af7ece2489b5cda8c5c59fcc39d57fff94bc28c`, Eltern
`80fff223b044f7dc939ff356762d27669b8620a0` und
`258a9d593ea9dcc5e46a59d059002e7cf6b5ff71`.
Sein Tree `ab342957e1f1cce68da6cd99bebca6a2499ca23b` ist exakt der zuvor mit
4.667 Tests geprüfte Stand. GitHub bestätigt, dass #421 konfliktfrei mergebar ist.
Anschließend wird ausschließlich dieser Wiederaufnahmestand aktualisiert.

Vorgehen: Nach erfolgreicher CI nur #421 mergen. #405–#418 nicht zusätzlich
mergen oder neu öffnen. `main` nicht zurücksetzen; ein Revert ist nicht nötig.
Bis zur CI-Freigabe bleibt #421 ein Draft. Die Prüfungen und Implementierung
unten beschreiben die früheren Zwischenstände zur Nachvollziehbarkeit.

## Geprüfter Ausgangspunkt

GitHub `main`: `258a9d593ea9dcc5e46a59d059002e7cf6b5ff71` (Merge #404).
Alle fünf Jobs des Push-Laufs 38414028830 sind erfolgreich; lokal bestehen
3.486 Tests mit aktiviertem Rust-Worker. Rote frühere PR-Läufe sind damit kein
Beleg für einen defekten aktuellen main. Die früher gemeldete Schlussfolgerung
war zu weitgehend.

## Wiederherstellung und Fortsetzung

Die inzwischen geschlossenen PRs #405 bis #417 enthalten die weiteren Modell-, QA-, Metadaten-,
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
