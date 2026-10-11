# Projektprüfung vor der Rust-Migration

Prüfstand: 11. Oktober 2026, `main` bei
`156fd805f11fb8afffe771be6b7d88a26d47d25d` (einschließlich des während der Prüfung gemergten #361). Der
[Review vom 1. Oktober](project-review.md) bleibt eine historische Bestandsaufnahme.
Der [Migrationsplan](rust-migration.md) baut auf diesem Prüfstand auf.

## Ergebnis und Umfang

Die vorhandenen fachlichen Grenzen sind brauchbar. Ein vorbereitender Umbau des
gesamten Projekts wäre unnötig. Die Prüfung umfasst die 48 Python-Module auf
Paketebene, Browsermodule, operative Skripte, Paketressourcen, Tests,
Dokumentation und offene Issues. Sie ersetzt weder einen Deutschland-Build noch
eine visuelle Abnahme aller veröffentlichten Diagramme.

Die größten Einzeldateien sind `svg_renderer.py` (2.966 Zeilen), `app.js`
(2.652), `regional.py` (1.453) und `hydrology.py` (1.041). Größe allein belegt
keinen unbenutzten Code. Kleine Komponenten werden nur dann weiter getrennt,
wenn eine konkrete Änderung oder ein gemessener Engpass das verlangt.

## Bereinigung und Entscheidungen

| Bestandteil | Befund und Entscheidung |
| --- | --- |
| `graph.distances_from_mouth` | Einzige Namensreferenz im Python-Quellcode, Skripten und Tests war die Definition. Unbenutzten Dijkstra-Wrapper entfernt; keine dokumentierte CLI oder Modell-Schnittstelle betroffen. |
| Web-/Skripttests | Drei Erwartungen waren hinter aktuellen Änderungen zurückgeblieben: Messwerttitel, gemeinsame Chevron-Palette und DACH-Standardextrakt. Erwartungen aktualisiert; ungültige explizite Extraktauswahlen werden weiterhin geprüft. |
| Architektur-/Performance-Doku | Stehende Gewässer, Publikationsfilter und inkrementelle Wiederverwendung nachgezogen. Alte Review-Zahlen ausdrücklich historisch markiert. |
| Entwurfs-SVG und See-Vorschauen | Behalten: getrennte Entwürfe mit reproduzierbaren Fixtures, keine versehentlichen Produktionsartefakte. |
| `terminal-connections.md` / `waterway-terminal-connections.md` | Behalten: erstere beschreibt belegte Kanalrichtungs-Korrekturen, letztere die allgemeine Identitäts-/Topologieregel und interne Wasserflächen. Gegenseitig verlinkt; keine pauschale Zusammenlegung. |
| OSM-Editor und OSM-Kartenlink | Behalten: Browserfunktionen für bereits bekannte Objekte; keine zweite hydrologische Analyse. |
| CLI-Aliase, `--resume`, per-Gewässer-Fehlerisolierung | Behalten: explizite Kompatibilität bzw. Wiederaufnahme mit unveränderten Eingaben. `--incremental` ist der inhaltsgeprüfte Weg nach Änderungen. |
| Manpages | Bereits entfernt; Wheel-Prüfung schützt gegen erneute Auslieferung. |
| Build-Reports, Metriken, Renderzustand | Lokal erforderlich für Diagnose, Laufzeitvergleich und Cache. Keine Browser-Startdaten; Upload-Ausschlüsse bleiben bestehen. |
| Einzugsgebiete / Höhenprofile / Deltas | Vorhandene Einzugsgebietsfunktionen behalten. Höhenraster und Deltas bleiben zurückgestellt; keine Erweiterung durch die Migration. |

Die Referenzsuche ist ein statischer Hinweis, kein Beweis, dass niemand außerhalb
des Projekts einen Python-Helper importiert. Weitere ähnlich aussehende Helfer
haben unterschiedliche Regeln für Erfassung, QA und Darstellung und werden
deshalb nicht vorsorglich gelöscht.

## Letzte Fixes und verbleibende Lücken

| Bereich | Stand im geprüften `main` |
| --- | --- |
| Stehende Gewässer | Eigene Identitäten, Detailansicht, Suche/Karte und radiales Diagramm; Standardpalette gemeinsam mit Fließgewässern. |
| Wikidata-Quellen | OSM und Flussdiagram.me als getrennte Referenzen, jeweils mit Abrufdatum. Diese Trennung gehört in die Export-Vergleichstests einer späteren Portierung. |
| Fakten und Messwerte | Reine sichtbare Werte, Rangfilter und Zusammenfassung von Messwerten; berechnete Hauptlauflänge höchstens zwei Dezimalstellen. Fläche und Umfang in Gewässerdaten nach oben auf zwei Dezimalstellen. |
| See-Endanschlüsse | Quell- und Mündungsgewässer verwenden gespiegelte Randbögen. Generische Anschlussregeln müssen bei allen Layouts erhalten bleiben. |
| #361 | Während der Prüfung gemergt und übernommen: Wasserfläche im Faktenabgleich mit Rohwertvergleich und auf zwei Dezimalstellen aufgerundeter Anzeige. |
| Umfang im Faktenabgleich | `metadata.js:waterbodyFactRows` formatiert Umfang noch mit drei Dezimalstellen, während die Gewässerdaten zwei verwenden. Separater kleiner Folgefix mit Verhaltenstest nötig; Rohwerte bleiben für Vergleiche ungerundet. |
| Lizenz (#179) | Kein Projekt-Lizenztext im Repository. Entscheidung des Eigentümers steht aus; keine Lizenz erfinden. Vor Rust-Binärveröffentlichung Code-, Daten- und mitgelieferte Bibliothekslizenzen klären. |

Die offenen Issues #290 (SVG), #313 (Mühlengraben/Sieber) und #253
(Varleybach/Grane) sind weiterhin Abnahmefälle. Vorhandene allgemeine Fixes
belegen noch keine fehlerfreie aktuelle Veröffentlichung dieser drei Ansichten.
#182 enthält inzwischen teilweise umgesetzte Einzugsgebietsfunktionen; amtliche
Geometrien sind keine eigenständige weltweite Berechnung. Issue-Status und
verbleibender Umfang sollten entsprechend abgegrenzt werden. #354
(Wasserstände), #167 (Höhenprofile) und #86 (Deltas) bleiben eigenständige Vorhaben.

## Risiken vor der Migration

1. **Gleichwertige Pfade:** `main_component`, `choose_mouth` und `main_path`
   wählen bei gleichen Bewertungen teilweise nach Iterationsreihenfolge.
   Insbesondere die Menge `main_edge_keys` ist keine dokumentierte fachliche
   Reihenfolge. Das ist ein Risiko für Python-/Rust-Parität, kein hier
   nachgewiesener Fehler eines bestimmten Flusses. Tie-Fälle zunächst als
   Fixtures erfassen; eine neue Auswahlregel nur als gesonderten fachlichen Fix
   einführen, nicht nebenbei beim Portieren.
2. **Geometrie:** NetworkX, PROJ und GEOS liefern unterschiedliche Teile der
   Semantik. Eine neue Bibliothek kann Inseln, Randkontakte, Multipolygone oder
   geodätische Längen anders behandeln. Keine Bibliotheksgleichwertigkeit ohne
   Nachweis annehmen.
3. **Cache:** `generator_digest` kennt Python-Quellen und Styles. Rust-Version,
   Protokollversion und tatsächliches Backend müssen vor dem ersten produktiven
   Rust-Ergebnis in die Cache-Abhängigkeiten aufgenommen werden.
4. **Transportkosten:** Graphen werden heute als NetworkX-Objekte weitergereicht.
   Eine Rust-Berechnung mit anschließender vollständiger Rekonstruktion kann
   teurer sein. Serialisierung, Kopien und Spitzen-RAM mitmessen.
5. **Darstellung:** Quell-/Mündungsfortsetzungen, Kilometer-Deduplizierung und
   Labelplatzierung sind Abnahmebedingungen, keine nachträgliche Verschönerung.
   Die [Layoutanforderungen](rendering-layout-requirements.md) bleiben verbindlich.

## Validierung

Der erste vollständige Lauf auf dem unveränderten Snapshot ergab **778 bestandene
und drei fehlgeschlagene Tests**. Alle drei Fehler betreffen die oben benannten
alten Erwartungen. Nach dem Abgleich der Erwartungen und Übernahme von #361 besteht die Suite
mit **783 Tests**. Shell-/JavaScript-Syntax und lokale Markdown-Dateilinks sind
geprüft. Das Wheel wird ohne Build-Isolation gebaut und mit vorinstallierten
Abhängigkeiten in einer separaten virtuellen Umgebung geprüft. Paketprüfung umfasst gebaute
Wheel-Ressourcen und alle elf CLI-Einstiegspunkte außerhalb des Quellverzeichnisses.
Lokale Ausführung: Python 3.12; Python 3.10 bleibt Aufgabe der vorhandenen CI.

Es liegen für diesen Review keine neuen PBF-Laufzeitmessungen, keine vollständige
DACH-Sichtprüfung und keine Rust-Messungen vor. Deshalb gibt es weder eine
Geschwindigkeitszusage noch eine Freigabe zur Backend-Umstellung.
