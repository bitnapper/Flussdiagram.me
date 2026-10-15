# Native Ereignis-Container am Hauptlauf

Protokoll 73 ergänzt `event_containers`: je sichtbarem Hauptlaufereignis Modellindex und zwei Fragmente für öffnende und schließende Gruppe. Rust liefert die bisherige Ereignis-ID, die Ereignis-/Typklassen und das zum Identitätstyp passende OSM-Datenattribut. Es werden keine neuen Attribute oder Titel hinzugefügt.

Die endgültige Sichtbarkeitsreihenfolge bleibt erhalten. Fehlende Identitäten verwenden weiterhin node/None, große OSM-IDs bleiben Dezimalzeichenketten. Gleiche OSM-IDs und mehrfach referenzierte Modellobjekte bleiben einzelne Platzierungen. Die native Metro-Ausgabe übernimmt die Container nach der abschließenden Planung.

Der Adapter prüft Listenform, Anzahl, Modellindizes und Fragmenttypen, genaue Gruppenabschlüsse, XML, IDs, Klassen und das Identitätsattribut. Zusätzliche Elemente, Attribute und Deklarationen werden abgelehnt. Compare prüft außerdem die exakten Fragmentzeichenketten. Fehler überschreiben keine vorhandenen SVG-Dateien.

Der native Pfad benötigt keine Python-Serializer mehr für die einzelnen Hauptlauf-Ereignisgruppen, Symbole, Texte, Führungslinien oder Trefferflächen. Python setzt die Fragmente weiterhin in die Ereignisebene ein und erzeugt Debugkarten. Die äußere Ebene und das Gesamtdokument bleiben Python; Python bleibt Standard. Diese Stufe enthält keine Leistungszusage oder neue atomare Gesamt-SVG-Veröffentlichung.

Tests decken alle Ereignistypen, Identitätstypen, fehlende und große IDs, gemeinsame Kilometer, wiederholte Objekte, leere Ebenen, gedrängte Texte, Quellfortsetzungen und Mündungen ab. Der abschließende Nachweis steht unter `docs/migration-proofs/event-container-svg-reference-20261015.json`.
