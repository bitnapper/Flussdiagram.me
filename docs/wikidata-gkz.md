# Fehlende LAWA-Kennzahlen nach Wikidata exportieren

`riverfahrplan-wikidata-gkz-export` erzeugt eine Prüftabelle und QuickStatements für fehlende Aussagen zur deutschen LAWA-Gewässerkennzahl ([P3866](https://www.wikidata.org/wiki/Property:P3866)). Es führt ausschließlich Leseanfragen an Wikidata aus. Es legt keine Items an, ersetzt keine vorhandenen Kennzahlen und ergänzt keine Quellen an bestehenden Aussagen.

## Ablauf

Nach `git pull` die Installation aktualisieren:

```sh
pip install -e '.[dev]'
```

Der Einzugsgebietsimport speichert jetzt zusätzlich die amtlichen GKZ-Belege. Ältere importierte Gebiete müssen einmal erneut importiert werden; eine bereits mit `--save-input` gespeicherte Datei kann dafür offline wiederverwendet werden. Beispiel Oker:

```sh
riverfahrplan-catchments \
  --output dist-harz \
  --river-id Q701512 \
  --gkz 482 \
  --input var/catchments/oker-nlwkn.geojson
```

Falls die Quelldatei fehlt, stattdessen `--nlwkn --save-input var/catchments/oker-nlwkn.geojson` verwenden. Ein PBF-Neubuild ist nicht erforderlich. Der Export betrachtet alle aktuell in `catchments-index.json` registrierten Gewässerimporte und deren direkte Nebenflüsse; veraltete, nicht mehr indizierte Dateien bleiben unberücksichtigt.

```sh
riverfahrplan-wikidata-gkz-export \
  --output dist-harz \
  --review gkz-review.csv \
  --quickstatements gkz-import.txt
```

Beide Exportdateien müssen unterschiedliche Pfade außerhalb des Buildordners haben. Sie sind lokale Prüfdateien und werden nicht als Web-Assets veröffentlicht. Die Ausgabe nennt Anzahl und Status der Kandidaten sowie die vollständigen Dateipfade. Bei fehlgeschlagenen Leseanfragen wird mit Fehlerstatus abgebrochen, ohne bestehende Exportdateien zu ersetzen.

Die CSV enthält Gewässername, Build-ID, Wikidata-ID, vorgeschlagene Kennzahl, aktuelle Werte, Status, Zuordnungsgrund, OSM-Identitäten, amtlichen Namen, Quellenlink, Abrufdatum, Prüftag und die vom Query Service gemeldeten Wikidata-IDs mit derselben Kennzahl (`code_owners`). Kennzahlen bleiben im Export Zeichenketten; beim Öffnen der CSV in Calc die Spalte als Text importieren. Externe Texte, die als Tabellenformel ausgeführt werden könnten, erhalten ein vorangestelltes Apostroph.

Die QuickStatements-Datei enthält ausschließlich `ready`-Ergänzungen. Vor dem Import die Prüftabelle kontrollieren. Jede Ergänzung enthält die konkrete amtliche Datensatz-URL als Referenz (`S854`) und das Abrufdatum dieser Quelldaten (`S813`), nicht das Datum des späteren Exports. Bestehende gleiche Aussagen erscheinen nur in der Prüftabelle. Zum tatsächlichen Import die Datei selbst an QuickStatements übergeben; es gibt keinen automatischen Upload.

## Was als bestätigt gilt

Gebietskennzahl (`gkz`) und Gewässerkennzahl (`gwz`) sind im NLWKN-Dienst getrennte Attribute. Eine Teilgebietsnummer darf nicht allein wegen räumlicher Nähe oder gemeinsamem Präfix als Kennzahl eines Gewässers exportiert werden. Dieser Adapter verlangt deshalb:

- Eine einzelne, syntaktisch gültige `ref:fgkz` an den exakten OSM-Ways/Relationen des Hauptlaufs oder eines direkten `tributary`-Astes. Abweichende Kennzahlen auf diesen Objekten blockieren den Export.
- Einen einzelnen amtlichen Datensatz mit derselben `gkz` und expliziter `gwz` (Gewässerkennzahl). Das Feld `gew_abschn` darf leer sein; `kennung` ist keine Voraussetzung für den Kennzahlbeleg. Entscheidend ist die amtliche `gwz`, nicht eine angenommene Bedeutung der Polygonkennzeichnung.
- Einen übereinstimmenden Gewässernamen, nach Normalisierung von Groß-/Kleinschreibung, Unicode und Leerzeichen. Namen alleine reichen nicht als Zuordnung.
- Gespeicherte amtliche Objekt-ID, Quelle, Lizenz und ein gültiges Abrufdatum. Widersprüchliche Wikidata-Tags an den exakten OSM-Objekten blockieren ebenfalls.

`--gkz` allein bestätigt keine Zuordnung. Namensabweichungen werden als Prüfbedarf ausgegeben und nicht anhand ähnlicher Namen aufgelöst. Andere amtliche Quellen benötigen einen eigenen Adapter für ihre Attribute und Belegregeln. Das Einzugsgebiet kann geometrisch unvollständig sein und dennoch einen eindeutigen amtlichen Gewässerkennzahlbeleg enthalten; die Flächenabdeckung wird nicht mit der Qualität des Kennzahlbelegs verwechselt.

## Abgleich und Status

Der Export liest die aktuellen Aussagen der Kandidaten über die Wikibase-API in Gruppen von höchstens 50 Items. Zusätzlich wird über den Wikidata Query Service geprüft, ob eine Kennzahl bereits einem anderen Item zugeordnet ist; auch veraltete Aussagen werden dabei berücksichtigt. Der Query Service kann gegenüber Wikidata zeitlich verzögert sein. Deshalb den Export zeitnah vor dem Import neu ausführen; die Datei stellt den geprüften Zeitpunkt dar, keine dauerhafte Garantie gegen zwischenzeitliche Änderungen.

| Status | Bedeutung |
| --- | --- |
| `ready` | Amtlicher Beleg bestätigt, P3866 fehlt, keine erkannte andere Zuordnung; Statement erzeugt. |
| `existing` | Dieselbe Kennzahl ist bereits vorhanden; keine Ergänzung. |
| `conflict` | Abweichender Wert, unbekannter/ausdrücklich fehlender Wert, veraltete Aussage oder widersprüchliche Zuordnung; kein Statement. |
| `review` | Belege fehlen oder sind mehrdeutig; bei Altimporten erneut importieren. |
| `no_wikidata` | Keine gültige Wikidata-ID; Name, Kennzahl und OSM-Identitäten bleiben als Prüfkandidat erhalten. |
| `unavailable` | Item fehlt, wurde weitergeleitet oder enthält keine vollständig prüfbaren Daten. |
| `duplicate` | Dieselbe bestätigte Ergänzung wurde schon aus einem anderen Gewässerimport erzeugt. |

Gewässer ohne Wikidata-ID werden nicht automatisch neu angelegt. Für die bestehende umfassendere Kandidatenliste fehlender Nebenflüsse bleibt `riverfahrplan-wikidata-import` zuständig; die GKZ-Prüftabelle kann über die OSM-Identitäten damit abgeglichen werden. Seitenläufe, Transfers und Unternebenflüsse werden nicht als zusätzliche Kandidaten eingesammelt.

Der Export benötigt Netzwerkzugriff auf die Wikibase-API und den Wikidata Query Service, ruft aber nicht erneut den NLWKN-Dienst ab. Amtliche Belege stammen aus dem gespeicherten Import. Fehlende oder unvollständige API-Antworten werden nie als „Kennzahl fehlt“ interpretiert.

## Vorübergehende Wikidata-Auslastung

Der interaktive Export setzt beim Lesen der Items keine `maxlag`-Sperre. Eine Verzögerung des Query Service blockiert deshalb nicht allein die Wikibase-Leseabfrage. Für unbeaufsichtigte Läufe ist nach der [MediaWiki-Empfehlung](https://www.mediawiki.org/wiki/Manual:Maxlag_parameter) `--maxlag 5` vorgesehen. Das verändert weder den separaten Kennzahl-Abgleich im Query Service noch die Regeln für bestätigte Ergänzungen.

Explizite vorübergehende Ablehnungen (`maxlag`, `ratelimited`, HTTP 429 und HTTP 503 mit `Retry-After`) werden höchstens zweimal wiederholt. Die Wartezeiten betragen mindestens fünf bzw. zehn Sekunden und beachten längere `Retry-After`-Angaben. Verlangt der Dienst mehr als 30 Sekunden Pause, bricht der interaktive Lauf mit einem Hinweis auf einen späteren Versuch ab, statt zu früh erneut anzufragen. Wartezeiten werden im Terminal angezeigt. Allgemeine Proxy-/Query-Timeouts werden nicht automatisch wiederholt. Bei endgültigem Fehler bleiben bisherige Exportdateien unverändert; es entstehen keine Statements aus unvollständigen Antworten.

Die Prüftabelle unterscheidet fehlende amtliche Codes (`official_code_missing`), doppelte Codes (`ambiguous_official_code`), abweichende Gewässerkennzahlen (`official_watercourse_code_mismatch`) und abweichende Namen (`official_name_mismatch`). Ein eindeutiger amtlicher Datensatz bleibt auch bei einer Namensabweichung samt Quellenlink erhalten, damit diese konkret geprüft werden kann. Nach Aktualisierung dieser Belegprüfung bereits importierte Gebiete erneut aus den gespeicherten Rohdaten importieren, damit zuvor verworfene Datensatzattribute erhalten werden.
