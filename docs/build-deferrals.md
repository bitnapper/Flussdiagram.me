# Bewusst zurückgestellte Gewässer

Der regionale Build enthält eine kleine, begründete Liste in `src/flussdiagramme/build_deferrals.py`. Sie ist eine lokale Projektentscheidung, keine Änderung oder Bewertung des OSM-Schemas:

| Kennung | Kategorie | Begründung |
| --- | --- | --- |
| Q91891598 | unsupported_special_case | Baggerelbe Derben ist ein derzeit nicht unterstützter Sonderfall. |
| Q258109 | incomplete_mapping | Kleine Schweimke ist unvollständig gemappt; eine belastbare Quelle zur Korrektur fehlt. |

Diese Fälle werden vor Rendering und Cache-Wiederverwendung zurückgestellt. Sie erhalten kein neues Diagramm und keinen Link auf ein eigenes Diagramm aus anderen neu erzeugten Gewässern. Der räumliche Katalog darf die vorhandene OSM-Geometrie weiterhin ohne verfügbares Diagramm enthalten. Bereits vorhandene Dateien werden nicht durch diese Entscheidung gelöscht; der normale vollständige Build mit Cleanup entfernt alte Ausgaben. Der einzelne CLI-Renderer bleibt für gezielte Untersuchungen nutzbar.

`build-report.json` führt die Fälle als `deferred` oder `review_required`, mit Kategorie, Begründung und Prüfstand. Die Summary zählt `deferred_rivers` und `review_required_rivers` getrennt von `failed_rivers`. Abschlussmeldung und Apprise-Zusammenfassung nennen diese Zahlen. Bestehende strukturelle QA-Befunde bleiben sichtbar: Bekanntes unvollständiges Mapping wird nicht als korrekt ausgegeben, zählt aber nicht als fehlgeschlagenes Rendering.

## Änderungen erkennen

Der Loader bewahrt derzeit keine OSM-Objektversionsnummern auf. Deshalb wird ausdrücklich ein **Inhaltsfingerprint** (`loaded_osm_content_sha256`) gespeichert, keine erfundene OSM-Version. Er berücksichtigt die geladenen Tags, Relation-Mitglieder und ihre Rollen, Way-Knotenfolgen sowie Node-Koordinaten des Gewässerausschnitts. Auch relevante Umgebungsdaten und Änderungen am PBF-Ausschnitt können eine erneute Prüfung auslösen. Dateiname, Zeitstempel, Layout und Renderer-Code allein ändern diesen Prüfstand nicht. Nicht geladene Daten und reine OSM-Metadatenänderungen ohne Inhaltsänderung können damit nicht erkannt werden.

Bei der ersten Verarbeitung wird der Ausgangsstand erfasst (`baseline_created: true`). Bei unveränderten Daten bleibt der Fall `deferred`. Bei einer Änderung wird er `review_required`; das Diagramm bleibt zurückgestellt und die Begründung verlangt eine erneute Prüfung. Der Build überschreibt den ursprünglichen Fingerprint dabei ausdrücklich nicht. Weitere Builds melden die Änderung weiterhin.

Der Prüfstand liegt neben dem Ausgabeverzeichnis, beispielsweise `dist-germany-review-state.json`, und überlebt das Cleanup von `dist-germany`. Er gehört nicht ins Webverzeichnis und wird bei einem Upload dieses Verzeichnisses nicht mit übertragen. Für andere Ausgabeverzeichnisse gibt es eigene Prüfstände. Die Datei sollte lokal erhalten bleiben; ohne sie wird beim nächsten Lauf erneut ein Ausgangsstand erfasst.

Nach manueller Prüfung kann der einzelne Eintrag unter `rivers` aus dieser Datei entfernt werden. Der nächste Build übernimmt dann den aktuellen Stand als neuen Ausgangsstand. Nur nach bewusster Bestätigung tun; nicht die gesamte Datei bei jedem Build löschen. Wenn die Zurückstellung aufgehoben werden soll, wird der betreffende Eintrag stattdessen aus `DEFERRALS` entfernt; danach erfolgt wieder die normale Verarbeitung.

Schochenalpbach (zurückgestellte Delta-Unterstützung) und Grønå (fehlende dänische Daten im Deutschland-Ausschnitt) stehen nicht auf dieser Liste.
