# Experimentelles Geländeprofil (#167)

Die optionale CLI liest die bereits erzeugte `river.geojson` und ein lokal bereitgestelltes georeferenziertes Höhenraster (beispielsweise GeoTIFF). Sie misst ausschließlich entlang der GeoJSON-Linie mit `feature_type=main_stem` von Quelle zu Mündung. Das Ergebnis ist eine separate JSON-Datei; der normale Build, die Kilometerangaben und Nebenarme bleiben unberührt.

```sh
python -m pip install '.[elevation]'
flussdiagramme-elevation build/Q123/river.geojson \
  --dem /pfad/zum/dem.tif \
  --source 'Name, Herausgeber, Version und Lizenz der DEM-Datei' \
  --vertical-datum 'Höhenbezug der Datenquelle' \
  --spacing-m 100 \
  --output build/Q123/elevation-profile.json
```

Die Pfade im Beispiel an die eigene Ausgabe anpassen. `--source` ist verpflichtend, damit jede Stichprobe ihrer Quelle zugeordnet werden kann; Lizenz und Höhenbezug sind vor einer Veröffentlichung anhand der konkreten Datenquelle zu prüfen. Fehlende Rasterwerte erscheinen als `null`. Das Profil bezeichnet die Geländeoberfläche, nicht den Wasserspiegel, die Sohlenhöhe oder die Tunnelhöhe. Das Raster wird weder heruntergeladen noch in die Website eingebaut. Die zurückgelegte Strecke ist geodätisch entlang der GeoJSON-Geometrie berechnet und kann geringfügig von den kartografischen Flusskilometern abweichen. Eine UI-Darstellung ist noch nicht Teil dieses Prototyps.
