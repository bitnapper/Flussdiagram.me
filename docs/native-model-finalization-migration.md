# Quellen und vollständiges Modell aus gehaltenem Zustand

`dataset_model_finalize(dataset_key, model_key, save_as=..., way_river_ids=...)`
setzt nach `dataset_model_branches` fort. Der Aufruf liefert ausschließlich
ein Handle; `/model` enthält das vollständige neutrale `RiverModel.as_dict()`-
Format. Auch synthetische R-/W-Identitäten erhalten die bisherige Darstellung
mit `river_id` und leerem `wikidata_id`.

Rust komponiert benannte Quellzuflüsse, verbrauchte Quellzweige, das
Formationsereignis, bewiesene Terminal-Spender, eindeutige vollständige
Seitennetz-Spender und gerichtete Quellfortsetzungen. Darauf folgen die
Quellbeschreibung, Quellpriorität, Identitätsanreicherung, stabile Ereignis-
und Zweigsortierung sowie sämtliche Modellmetadaten. Bestehende Fachkerne
bleiben für diese Entscheidungen verantwortlich. Python übergibt nur Handles,
Unicode-Faltung und die optionale deklarative Way-/Fluss-ID-Zuordnung.

Endpunktkandidaten werden mit der final übergebenen ID-Zuordnung nativ erneut
ermittelt. Dadurch können spätere IDs keine veraltete Fortsetzung aus einem
früheren Aufruf übernehmen. Bei Formation werden nur die verbrauchten
repräsentativen Zweige entfernt; bei einem Spender nur dessen ausgewählter
Listenplatz. Untergeordnete Ereignisse und Zweige bleiben unverändert.
Kompakte Hauptlaufereignisse erhalten vor der finalen Sortierung wieder ihre
vollständigen Modellfelder einschließlich der OSM-Knoten-ID.

Das fertige Modell wird unter einem eigenen Feld gehalten. Die bisherigen
Zwischenfelder bleiben als reproduzierbare Eingabe erhalten, sodass dieselbe
Fortsetzung auch auf ihrem eigenen Ergebnis wiederholbar bleibt. Datensatz-
revisionen und atomare Ergebnisablage nutzen den vorhandenen Worker-Vertrag.

Die neuen PBF-Vergleichsfälle prüfen das gesamte Modell gegen den normalen
Python-Treiber, einschließlich Quellbildung und -veto, Wasserflächen-/Quell-
Priorität, Quellen und benannten Punkten, Spenderauswahl,
Fortsetzungsrichtungen, Relationsrang, leeren und nachgereichten IDs,
synthetischen Identitäten, Alternativrouten, Zufallsgraphen und Fehlerfällen.
Während der nativen Verkettung sind der Python-Modelltreiber,
Quell-/Spender-/Finalisierungsalgorithmen und `GEOD.inv` gesperrt. Die
Modellwiederherstellung mit `RiverModel.from_dict` wird ebenfalls geprüft.

Python bleibt Standard; der normale Modell-/Regional-/CLI-Treiber verwendet
weiter seine bisherigen Adapter. Ein öffentlicher nativer Gesamteinstieg und
dessen Integration bleiben weitere Arbeit. Interne JSON-Kopien bestehen;
keine Leistungszusage oder harte RSS-Grenze. Große reale PBF-/Zeit-/RSS-Abnahmen
stehen weiter aus.

## Prüfstand

Die abschließenden Debug-/Release-Prüfzahlen und der Quellnachweis folgen nach
dem vollständigen Prüflauf.
