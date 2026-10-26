# Betreiberlinks (#480)

P137-Betreiber werden im Faktenabgleich verlinkt: zuerst eine Wikipedia in den
Browsersprachen (einschließlich Sprachbasis wie `fr` für `fr-CH`), dann Englisch,
sonst Wikidata. Die deutsche Dokumentsprache ist kein zusätzlicher Link-Fallback.
Die vorhandene Abfrage der verwandten Wikidata-Objekte lädt zusätzlich Sitelinks;
es gibt keine separate Anfrage je Betreiber. Bei fehlgeschlagener Abfrage bleibt
der Wikidata-Link nutzbar. Die Links werden aus Sprachcode und Artikeltitel
gebildet, nicht aus ungeprüften URL-Schemata der API-Antwort.

Dies gilt für stehende Gewässer und für die neu ergänzte P137-Zeile bei Flüssen.
Die Webressourcen müssen neu veröffentlicht werden; keine Flussgeometrie muss
für die Linkänderung neu berechnet werden. 40 Tests der Browser-Metadatenlogik
bestanden, einschließlich fünf neuer Sprach-/Fallback-/URL-Fälle. Eine visuelle
Browser-Abnahme wurde nicht durchgeführt.
