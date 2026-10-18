# Gebietsabfragen pro Fluss bündeln

Der native Gebietsadapter kann Hauptpfad- und Zweigpunktabfragen zusammen an
den gehaltenen GEOS-Index senden. `area_query_batch` (Schema 104) überträgt
höchstens 1.024 geordnete Schema-102-Point-/Intersect-Anfragen. Ergebnisse
stehen in derselben Reihenfolge; größere Flüsse werden in mehrere Pakete
geteilt. Ein leeres Paket liefert eine leere Liste. Index-Modus und Pakete
mit mehr als 1.024 Anfragen werden abgewiesen.

Der vorhandene GEOS-Kontextthread führt die Abfragen nacheinander aus, ohne
weitere Prozesse, Kontexte oder Threads. Polygonregeln und Sortierung nutzen
dieselbe Query-Funktion wie Einzelabfragen. Ein Fehler liefert kein teilweises
Paketergebnis; der Index bleibt verwendbar und seine Buchung unverändert.

`NativeAreaIndex.intersect_and_points()` prüft Hülle, Indexschlüssel und
Ergebniszahl und verwendet für jedes Ergebnis dieselbe Metadaten-/Identitäts-
und Reihenfolgeprüfung wie zuvor. Öffentliche Gebietsobjekte, Feldreihenfolge
und Metadatenänderungen bleiben erhalten. Compare prüft zusätzlich gegen die
Python-Geometriereferenz. Freie Schema-44-Aufrufe und Python-Indizes behalten
ihre Einzelabfragen; Schema 102 bleibt für gehaltene Indizes verfügbar.

Die Schema-99/100-Dateianreicherung verwendet die neue Methode, wenn der Index
sie anbietet. Alle Pakete müssen erfolgreich validiert sein, bevor eine
Stagingdatei entsteht. Auch ein Fehler im zweiten Paket veröffentlicht daher
keine teilweise angereicherte Datei. Hashbindung und blockweise Dateikontrolle
bleiben erhalten. Dateiansicht, Koordinatenbildung und Dateisteuerung bleiben
in Python. Früher Indexaufbau und Budgetreservierung aus #478 bleiben erhalten.
Die Paketgrenze ist keine harte RSS-Grenze für die einzelnen Ergebnisse.

Worker für Schema 104 neu bauen:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```
