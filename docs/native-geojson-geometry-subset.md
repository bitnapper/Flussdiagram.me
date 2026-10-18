# GeoJSON-Geometrie auf benötigte Objekte begrenzen

Schema 93 (`model_geojson_roots`) bestimmt aus dem gehaltenen Batch-Modell die
für GeoJSON benötigten Knoten-, Way- und Relationskennungen. Der Aufruf nutzt
dieselbe Modellprojektion wie Schema 91/92, einschließlich einer Ebene von
Nebenarmen. Er erzeugt keine neuen Handles und verändert Besitz und Budget nicht.

Python ergänzt die erreichbaren Relations-Ways und deren Knoten. Relationszyklen,
unterschiedliche Dictionary-Schlüssel und OSM-Kennungen sowie gleiche
OSM-Kennungen mehrerer Relationsobjekte folgen der nativen Traversierung.
Fehlende Objekte bleiben fehlend. Alle Relationszeilen und ihre Reihenfolge
bleiben erhalten: Auch unbenutzte Relationen können zur öffentlichen
Hauptlaufidentität beitragen. Unbenutzte Knoten und Ways werden nicht übertragen;
ihre grundlegenden Koordinaten-, Kennungs- und Tagprüfungen bleiben erhalten.

Der gehaltene In-Memory- und Dateiexport verwendet die kleinere Auswahl.
Feature-Erzeugung, Koordinatenprüfung am ursprünglichen Datensatz, begrenztes
Dateilesen, Vergleichsmodus und atomare Veröffentlichung bleiben bestehen.
Freie Schema-47-/50-Aufrufe behalten ihre vollständigen Anfragen. Ein neu gebauter
Worker mit Schema 93 ist für gehaltene GeoJSON-Exporte erforderlich:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
```

Der zusätzliche Planaufruf hat eigene Anfrage- und Antwortkosten. Messungen
müssen beide Aufrufe und beide Übertragungsrichtungen berücksichtigen.
Vollständig native Publikation sowie die übrigen OSM-Adapter bleiben offen.
