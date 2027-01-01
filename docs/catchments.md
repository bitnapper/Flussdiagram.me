# Einzugsgebiete und Teilgebiete

## Standardquelle Catchment-DE

Regionale Builds und `flussdiagramme-catchments --all` verwenden den
bundesweiten Datensatz [Catchment-DE](https://geoportal.bafg.de/inspire/download/HY/catchment/datasetfeed.xml)
von WasserBLIcK, BfG und den zuständigen Landesbehörden unter
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Der Import benötigt
`ogr2ogr` aus GDAL (`sudo pacman -S gdal` auf CachyOS und Arch Linux).
Er lädt die File-Geodatabase beim ersten Lauf und hält das ZIP außerhalb der
Website im Cache.

Die automatische Zuordnung verlangt eine eindeutige OSM-Kennzahl
(`ref:fgkz`) und einen passenden amtlichen Namen zur Gewässerkennzahl
(`GEW_KZ`). Die Gebietskennzahl (`GEB_KZ`) bestimmt, welche Teilflächen
zusammengefasst werden. Gleiche Gebietskennzahlen können mehrere Teilflächen
enthalten. Die Karte lädt die Gebiete beim ausgewählten Fluss.

Einen bestehenden Website-Ordner kannst du ohne PBF-Neuimport aktualisieren:

```bash
flussdiagramme-catchments --all --output dist-dach/site --jobs 4
```

Der Lauf ersetzt die automatisch erzeugten NLWKN-Einträge durch bestätigte
Catchment-DE-Zuordnungen. Ein `--audit-only` liest nur die Attribute und ändert
keine Karteneinträge. `--refresh` lädt ein neues Archiv, und
`--input /pfad/zur/HY-P-Catchment-DE_GDB.zip` verwendet eine vorhandene Datei.
Die folgenden NLWKN-Beispiele gelten für den expliziten Altimport und
dessen Wikidata-Export.

Die Gewässerseite kann ein Ringdiagramm der vorliegenden Einzugsgebietsflächen anzeigen. Dieselben Teilgebiete werden als echte geografische Polygone auf der vorhandenen Karte dargestellt. Auswahl per Liste oder Kartenfläche hebt das Teilgebiet und den eindeutig zugeordneten Nebenfluss im Fahrplan hervor. Hover und Tastaturfokus im Fahrplan heben das zugehörige Teilgebiet hervor. Die Schaltfläche „Gesamtes Einzugsgebiet auf der Karte“ stellt den Kartenausschnitt ein.

Die Daten sind ein optionaler, vom OSM-Hauptpfad unabhängiger Zusatz. Es werden weder Höhenraster benötigt noch Abflussmengen aus Flächen abgeleitet. Hauptlauf, Längen und Ereignisreihenfolge ändern sich nicht. Ohne importierte Daten bleibt der Abschnitt verborgen; ein Fehler in diesem Zusatz verhindert das Laden eines Flussdiagramms nicht.

## Erster Import: Oker

Nach `git pull` die Installation aktualisieren, damit der neue CLI-Befehl verfügbar wird:

```sh
pip install -e '.[dev]'
flussdiagramme-catchments \
  --output dist-harz \
  --river-id Q701512 \
  --gkz 482 \
  --nlwkn \
  --save-input var/catchments/oker-nlwkn.geojson
flussdiagramme-web-assets dist-harz
```

Dafür muss `dist-harz/rivers/Q701512/river.json` bereits existieren. Für Deutschland entsprechend `dist-germany` verwenden. Ein erneuter PBF-Build ist nicht erforderlich. Die `--gkz` muss die bestätigte amtliche Gebietskennzahl des betrachteten Gewässers sein; sie wird nicht anhand von Namen oder räumlicher Nähe geraten.

Der Abruf verwendet den amtlichen [NLWKN-/Umweltkarten-Dienst, Layer Basiseinzugsgebiete](https://www.umweltkarten-niedersachsen.de/arcgis/rest/services/Hydro_wms/MapServer/13). Quelle, Abrufdatum und Lizenz werden im Export gespeichert und in der Webseite angezeigt. Die dokumentierte Namensnennung lautet NLWKN bzw. Nds. Ministerium für Umwelt, Energie und Klimaschutz; die Datenlizenz ist [Deutschland – Namensnennung 2.0](https://www.govdata.de/dl-de/by-2-0). Die [Nutzungsbedingungen des Hydrologie-Dienstes](https://numis.niedersachsen.de/trefferanzeige?docuuid=D920DF9D-F1C7-4556-88CD-36A2705B93CE) sind die maßgebliche Quellenangabe.

Der erste Live-Test am 3. Oktober 2026 verwendete die Oker-Seite auf flussdiagram.me und den amtlichen Dienst: 550 Gebietsobjekte, davon 473 terminale Gebiete. Die importierte Fläche betrug rund 1632,59 km² und ließ sich in elf Gruppen unterteilen. Sie deckte die ebenfalls gelieferte Gesamtgrenze nicht vollständig ab; dieser Stand wurde deshalb als `partial` ausgewiesen. Dies sind Prüfwerte dieses Abrufs und keine fest eingebauten Flussdaten.

## Aktualisieren und offline verwenden

Manuell importierte Zusatzdateien bleiben beim nächsten OSM-Build erhalten; für automatische Gesamtläufe gelten zusätzlich die unten verlinkten Cache- und Zuordnungsregeln. Wenn Zuordnungen oder Quelldaten geändert wurden, den Import erneut ausführen. Für einen reproduzierbaren Offline-Import:

```sh
flussdiagramme-catchments \
  --output dist-harz \
  --river-id Q701512 \
  --gkz 482 \
  --input var/catchments/oker-nlwkn.geojson
```

Der Import schreibt `catchments/<river-id>-<Inhaltshash>.geojson` und aktualisiert `catchments-index.json` atomar. Andere bereits importierte Flüsse bleiben im Index erhalten. Die Webseite lädt den kleinen Index erst nach der Gewässerauswahl und nur die Daten des ausgewählten Flusses. Vorhandene Nginx-Regeln für JSON/GeoJSON revalidieren den Index; die enthaltenen Dateinamen ändern sich mit dem Inhalt. Bei offenem Browser nach einem Import neu laden. Es entstehen keine zusätzlichen Live-Anfragen an den amtlichen Dienst im Browser.

## Zuordnung und Flächenbilanz

Der Dienst liefert neben Basiseinzugsgebieten auch verschachtelte Summengebiete. Importiert werden nur terminale Gebietskennzahlen; ein übergeordnetes Gebiet wird nicht noch einmal addiert. Größere Überschneidungen zwischen den verbleibenden Flächen führen zu einem Fehler. Kleine Grenzüberlappungen werden deterministisch in Gebietskennzahl-Reihenfolge entfernt, höchstens 0,01 km² und höchstens 0,5 % der kleineren Fläche je Überschneidung. Die bereinigte Fläche steht ausdrücklich im Export und in der Webseite. Beim ersten Oker-Abruf waren dies insgesamt rund 0,001744 km².

Flächen werden geodätisch aus den WGS84-Polygonen berechnet; Innenringe werden abgezogen. Vollständigkeit wird durch Vergleich der Vereinigung der Teilgebiete mit einer explizit gelieferten Gesamtgebietsgrenze geprüft. Fehlt diese Grenze oder weicht die Vereinigung um mehr als 0,001 % ihrer Fläche ab, ist die Abdeckung `partial`. Prozentwerte beziehen sich immer auf die vorliegende Fläche, nicht auf eine angenommene vollständige Einzugsgebietsfläche.

Zu einem Nebenfluss wird ein Gebiet nur über eine eindeutige `ref:fgkz` an dessen exakten OSM-Way-/Relation-Identitäten zugeordnet. Berücksichtigt werden ausschließlich direkte `tributary`-Äste. Seitenläufe, Transfers und Unternebenflüsse werden nicht als zusätzliche unabhängige Beiträge gezählt. Hierarchische Gebietskennzahlen teilen die enthaltenen terminalen Gebiete dem passenden bestätigten Nebenfluss-Code zu. Mehrdeutige doppelte Codes führen zu einem Fehler; fehlende oder widersprüchliche Codes bleiben unzugeordnet.

Der Rest heißt bewusst „Hauptlauf / nicht zugeordnete Teilgebiete“. Er ist nicht automatisch ausschließlich das direkte Einzugsgebiet des Hauptlaufs. Namen und Nähe werden nicht als Ersatz für eine fehlende Identität verwendet.

## Andere Datenquellen

`--input` akzeptiert eine GeoJSON-FeatureCollection mit gültigen, geschlossenen WGS84-Polygonen/MultiPolygonen. Jedes Feature benötigt `properties.gkz` als numerische Gebietskennzahl. Die Collection benötigt `source.name`, `source.url`, `source.license`; optional `source.license_url` und `source.retrieved`. Die hierarchische Bedeutung der Codes muss der verwendeten Quelle entsprechen. Beliebige Flächen mit ähnlich aussehenden Nummern dürfen nicht ohne Anpassung übernommen werden.

Ein deutschlandweiter Adapter, ein Einzugsgebietsprofil entlang der Kilometerachse und eine automatische Rasterableitung sind weitere Arbeitspakete für #182. Sie sind nicht Voraussetzung für die hier umgesetzte Teilgebietskarte und Flächenanteile.

## Wikidata-Ergänzungen

Der Import erhält zusätzlich die Belege für eindeutig zugeordnete amtliche Gewässerkennzahlen. `flussdiagramme-wikidata-gkz-export` kann daraus nach aktuellem Wikidata-Abgleich eine Prüftabelle und QuickStatements für fehlende P3866-Aussagen erzeugen. Voraussetzungen, Status und vollständige Befehle stehen in [wikidata-gkz.md](wikidata-gkz.md). Eine über `--gkz` ausgewählte Gebietsnummer allein berechtigt nicht zum Export einer Gewässerkennzahl.

## Automatischer Gesamtlauf und separate GKZ-Prüfung

`flussdiagramme-catchments --all --nlwkn` verarbeitet alle aktuellen Gewässer eines bestehenden Buildordners mit der bisherigen Quelle. `--audit-only` prüft zunächst nur Attribute und liefert zusätzlich eine Übersicht aller amtlichen Gewässerkennzahlen. Der Wikidata-Export kann diesen Bericht direkt über `--audit` verwenden. Vollständige Befehle, Cache-Regeln und Berichte stehen in [catchment-batch.md](catchment-batch.md).

## Räumliche Vorprüfung bei fehlendem amtlichem Namen

Bei Catchment-DE kann der Importbericht auch räumliche Prüfvorschläge für
Gewässer ohne amtlichen Namen (`NNN`) enthalten. Für eine Prüfung der
bestehenden Website ohne Änderungen an der veröffentlichten Einzugsgebietskarte:

```sh
make catchments ARGS="--audit-only --spatial-review"
```

Der Lauf aktualisiert die Prüfberichte. Als Vorschlag gilt ein Gewässer mit
einmalig belegter Kennzahl, wenn die Mündung höchstens 50 m vom Gebietsrand
entfernt liegt und mindestens 95 % des Hauptlaufs sowie 80 % der letzten 250 m
innerhalb der amtlichen Fläche liegen. Mehrfach belegte Kennzahlen bleiben
ungeprüft. Ein Abstand von mehr als 1 km zum Gebiet wird gesondert angezeigt.
Die Admin-Konsole zeigt beides im Filter **Quelle** unter **Einzugsgebiete**.
Ein Prüfvorschlag übernimmt keine Fläche in den Kartenindex.

Ein Entwurf zur Vereinheitlichung von OSM-Flusssystemen steht unter [Watershed-Relationen](watershed-relations.md).
