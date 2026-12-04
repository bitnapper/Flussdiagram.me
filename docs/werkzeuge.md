# Benötigte Werkzeuge

Installiere die Werkzeuge für die Aufgaben, die du auf diesem Rechner ausführst.

| Aufgabe | Werkzeuge |
| --- | --- |
| Repository auschecken | `git` |
| Betriebshelfer und Admin-Oberfläche | Python ab 3.10 mit `venv` und `pip`, anschließend `python -m pip install .` |
| Rust-Worker aus dem Quellcode bauen | Rust-Toolchain mit `cargo` und `rustc` sowie ein Systemlinker |
| Regionalen PBF-Build oder Website-Aktualisierung starten | `make`, `sh` und der Rust-Worker. Für PBF-Builds zusätzlich `osmium` aus `osmium-tool`. |
| PBF-Dateien aktualisieren | `make`, `sh`, `curl` und `git` für die Arbeit im Checkout. Für Replikationsdifferenzen zusätzlich `pyosmium-up-to-date` aus dem Python-Paket `osmium` und das separate Programm `osmium` aus `osmium-tool`. |
| Website per SSH veröffentlichen | `make`, `sh`, `rsync` und `ssh`. Auf dem Zielserver muss ebenfalls `rsync` verfügbar sein. |
| Build-Benachrichtigungen verschicken | `bash` und eingerichtetes `apprise`. Siehe [Benachrichtigungen](notifications.md). |
| Tests ausführen | `python -m pip install -e '.[dev]'`. JavaScript-Tests benötigen zusätzlich `node`. |
| Höhenwerkzeuge mit Rasterdaten verwenden | `python -m pip install '.[elevation]'` installiert Rasterio. |
| Amtliche Einzugsgebiete aus Catchment-DE importieren | `ogr2ogr` aus GDAL für `make catchments` und Builds mit aktiviertem Catchment-DE-Import. |
| HydroBASINS-Shapefile für die Einzugsgebietsprüfung nach GeoJSON exportieren | `ogr2ogr` aus GDAL und `unzip` zum Entpacken. |

Die [Einrichtung des Regionalbuilds](../REGIONAL.md#einrichtung-im-checkout) führt die Werkzeuge in der benötigten Reihenfolge zusammen.

## HydroBASINS-Export auf CachyOS und Arch Linux

```bash
sudo pacman -S gdal unzip
ogr2ogr --version
```

Der folgende Befehl erzeugt aus der feinsten HydroBASINS-Ebene einen
Prüfausschnitt für Harzer Oder und Oker. Führe ihn im entpackten Archivordner
aus. Die gleichnamigen Begleitdateien wie `.dbf`, `.shx` und `.prj`
müssen bei der `.shp` liegen.

```bash
ogr2ogr -f GeoJSON -t_srs EPSG:4326 \
  -spat 9.5 51.3 11.1 52.8 \
  -select HYBAS_ID,NEXT_DOWN,UP_AREA \
  hydrobasins-oder-oker.geojson hybas_eu_lev12_v1c.shp
```

Das Ergebnis enthält die vollständigen Polygone, die den Kartenausschnitt
schneiden. Die Zuordnung zu den einzelnen Flüssen erfolgt anhand der
Abflussverbindungen und der Lage der Mündungen.
