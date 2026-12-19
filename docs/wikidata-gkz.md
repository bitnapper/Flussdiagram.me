# Fehlende LAWA-Kennzahlen nach Wikidata exportieren

`flussdiagramme-wikidata-gkz-export` erzeugt eine Prüftabelle und QuickStatements für fehlende Aussagen zur deutschen LAWA-Gewässerkennzahl ([P3866](https://www.wikidata.org/wiki/Property:P3866)). Es führt ausschließlich Leseanfragen an Wikidata aus. Es legt keine Items an, ersetzt keine vorhandenen Kennzahlen und ergänzt keine Quellen an bestehenden Aussagen.

## Ablauf

`flussdiagramme-wikidata-gkz-export` liest standardmäßig `BUILD_OUTPUT`
aus `config/build.local.conf` oder aus der über `FLUSSDIAGRAMME_CONFIG` gewählten
Konfiguration. Es verwendet den gesamten importierten Bestand und schreibt
`gkz-review.csv` und `gkz.qs` im Arbeitsverzeichnis. Die Pfade lassen sich
wie im Beispiel unten ausdrücklich setzen.

Nach `git pull` die Installation aktualisieren:

```sh
pip install -e '.[dev]'
```

Der Export benötigt gespeicherte amtliche Belege. Die automatische Freigabe
für `P3866` verwendet derzeit die Belegregeln des NLWKN-Adapters. Ein
Catchment-DE-Import allein reicht für diese Freigabe nicht aus. Hat ein
älterer Import die Belege noch nicht gespeichert, kann eine mit
`--save-input` gespeicherte NLWKN-Datei offline erneut eingelesen werden.
Beispiel Oker:

```sh
flussdiagramme-catchments \
  --output dist-harz \
  --river-id Q701512 \
  --gkz 482 \
  --input var/catchments/oker-nlwkn.geojson
```

Falls die Quelldatei fehlt, stattdessen `--nlwkn --save-input var/catchments/oker-nlwkn.geojson` verwenden. Ein PBF-Neubuild ist nicht erforderlich. Der Export betrachtet alle aktuell in `catchments-index.json` registrierten Gewässerimporte und deren direkte Nebenflüsse; veraltete, nicht mehr indizierte Dateien bleiben unberücksichtigt.

```sh
flussdiagramme-wikidata-gkz-export \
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

Gewässer ohne Wikidata-ID werden nicht automatisch neu angelegt. Fehlende Nebenflüsse stehen in der Prüfliste des [Zufluss-Exports](wikidata-tributaries.md). Über die OSM-Identitäten lassen sich die Listen abgleichen. Seitenläufe, Transfers und Unternebenflüsse werden nicht als zusätzliche Kandidaten eingesammelt.

Eine fehlende Modell-ID wird beim Import aus den `wikidata`-Tags der exakt
zugeordneten OSM-Objekte ergänzt, wenn diese genau eine gültige Q-Kennung ergeben.
Eine vorhandene Modell-ID wird nicht überschrieben; widersprüchliche oder
ungültige Tags bleiben Prüffälle. Namen oder räumliche Nähe dienen nicht zur
Ermittlung einer Wikidata-ID.

Beim erneuten Export wird diese Ergänzung auch für ältere Kandidaten ohne ID
anhand des gespeicherten `rivers/<ID>/river.json` nachgeholt. Dabei werden nur
die im Kandidaten aufgeführten OSM-Objekte gelesen, auch bei Zuflüssen innerhalb
eines anderen Hauptgewässers. Die ergänzte ID gilt für GKZ- und Relationsprüfung.
Ein alter Identitätskonflikt wird nur aufgehoben, wenn die exakte OSM-Zuordnung,
die gespeicherte Kennzahl und sämtliche amtlichen Belege weiterhin passen.
Fehlende amtliche Belege werden dadurch nicht ersetzt. Die gespeicherten
Importdateien bleiben unverändert; bei vorhandenem Modell genügt ein erneuter
Export, ein PBF-Neubuild ist dafür nicht nötig.

Der Export benötigt Netzwerkzugriff auf die Wikibase-API und den Wikidata Query Service. Amtliche Pflichtbelege für Ergänzungen stammen aus dem gespeicherten Import. Zusätzliche Namensabfragen für den Konfliktbericht sind unten beschrieben. Fehlende oder unvollständige API-Antworten werden nie als „Kennzahl fehlt“ interpretiert.

## Vorübergehende Wikidata-Auslastung

Der interaktive Export setzt beim Lesen der Items keine `maxlag`-Sperre. Eine Verzögerung des Query Service blockiert deshalb nicht allein die Wikibase-Leseabfrage. Für unbeaufsichtigte Läufe ist nach der [MediaWiki-Empfehlung](https://www.mediawiki.org/wiki/Manual:Maxlag_parameter) `--maxlag 5` vorgesehen. Das verändert weder den separaten Kennzahl-Abgleich im Query Service noch die Regeln für bestätigte Ergänzungen.

Explizite vorübergehende Ablehnungen (`maxlag`, `ratelimited`, HTTP 429 und HTTP 503 mit `Retry-After`) werden höchstens zweimal wiederholt. Die Wartezeiten betragen mindestens fünf bzw. zehn Sekunden und beachten längere `Retry-After`-Angaben. Verlangt der Dienst mehr als 30 Sekunden Pause, bricht der interaktive Lauf mit einem Hinweis auf einen späteren Versuch ab, statt zu früh erneut anzufragen. Wartezeiten werden im Terminal angezeigt. Allgemeine Proxy-/Query-Timeouts werden nicht automatisch wiederholt. Bei endgültigem Fehler bleiben bisherige Exportdateien unverändert; es entstehen keine Statements aus unvollständigen Antworten.

Die Prüftabelle unterscheidet fehlende amtliche Codes (`official_code_missing`), doppelte Codes (`ambiguous_official_code`), abweichende Gewässerkennzahlen (`official_watercourse_code_mismatch`) und abweichende Namen (`official_name_mismatch`). Ein eindeutiger amtlicher Datensatz bleibt auch bei einer Namensabweichung samt Quellenlink erhalten, damit diese konkret geprüft werden kann. Nach Aktualisierung dieser Belegprüfung bereits importierte Gebiete erneut aus den gespeicherten Rohdaten importieren, damit zuvor verworfene Datensatzattribute erhalten werden.

## Konflikte konkret korrigieren

Zusätzlich zur CSV entsteht jetzt automatisch ein lesbarer Bericht neben ihr: bei `--review gkz-review.csv` heißt er `gkz-review.conflicts.md`. Mit `--conflicts anderer-bericht.md` kann der Pfad geändert werden. Der Bericht nennt das betrachtete Gewässer, seine aktuellen P3866-Werte, den amtlichen Beleg und die anderen Wikidata-Items mit Namen, direkten Links, Aussage-IDs und Rängen. Die CSV erhält dieselben Hinweise in `explanation`, `action` und `code_owner_details`. Bis zu fünf Konflikte werden außerdem direkt im Terminal erläutert.

Wenn die Kennzahl am betrachteten Gewässer bereits korrekt ist, wird ausdrücklich keine Änderung daran vorgeschlagen. Stattdessen werden die anderen Items aufgeführt, an denen dieselbe Nummer steht. Deren Aussagen werden aus der aktuellen Wikibase-API gelesen; bestätigt diese den Query-Service-Treffer nicht mehr, steht im Bericht ein Hinweis auf den möglicherweise verzögerten Index. Daraus wird kein Korrekturauftrag abgeleitet.

Für Ersatzwert-Vorschläge verwendet der Bericht vorhandene bestätigte Importbelege. Zusätzlich kann er amtliche Datensätze nach den Namen der anderen Wikidata-Items suchen. Ein reiner Namenstreffer ist ausdrücklich **keine bestätigte Item-Zuordnung**: Der Bericht zeigt den möglichen Ersatzwert mit Quellenlink und fordert eine Identitätsprüfung vor der Änderung. Mehrdeutige Treffer werden nicht zu einem eindeutigen Ersatzwert zusammengefasst. Solche Korrekturvorschläge erscheinen niemals in der ausführbaren QuickStatements-Datei; diese bleibt auf bestätigte Ergänzungen beschränkt.

Beispiel: Abzucht (Q336685) und Gose (Q464715) wurden im alten Bestand beide mit 48214 geführt; ein amtlicher Namenstreffer nennt für Gose 482144. Dieser Treffer allein bestätigt keinen Wertwechsel. Ist 48214 am Gose-Item inzwischen veraltet und 482144 aktiv, kennzeichnet der Bericht den alten Datenstand und verlangt keine erneute Wikidata-Korrektur. Werte und Namen sind nicht im Exportprogramm fest eingebaut.

Für zusätzliche amtliche Namenstreffer erfolgt standardmäßig eine kleine Namensabfrage beim NLWKN-Dienst. Alternativ kann ein gespeicherter Rohabruf verwendet werden:

```sh
flussdiagramme-wikidata-gkz-export \
  --output dist-harz \
  --review gkz-review.csv \
  --quickstatements gkz-import.txt \
  --official-input var/catchments/oker-nlwkn.geojson
```

Dann wird für diese Vorschläge nicht erneut der amtliche Dienst abgefragt. Das Abrufdatum stammt aus der gespeicherten Quelldatei. Ein fehlgeschlagener optionaler Namensabruf wird als Warnung im Bericht ausgegeben; die vollständigen Wikidata-Prüfungen und die Pflichtbelege für Ergänzungen bleiben erforderlich. Alle drei Ausgabedateien müssen unterschiedliche Pfade außerhalb des Buildordners haben und dürfen die amtliche Quelldatei nicht überschreiben. Für die Erweiterung des Berichts genügt die Aktualisierung der Installation und ein neuer Exportlauf; kein PBF- oder Einzugsgebiets-Neubuild.

Der Bericht zeigt alle aktuell gelesenen P3866-Werte samt Rang. Eine nur mit `deprecated` gespeicherte alte Kennzahl wird als veraltete Aussage gekennzeichnet, nicht als Auftrag zur erneuten Korrektur. Ist der vorgeschlagene Ersatzwert bereits aktiv vorhanden, steht dies ausdrücklich im Bericht. Bleibt zusätzlich noch die alte Nummer aktiv, wird nur deren Prüfung vorgeschlagen, keine doppelte Ergänzung des richtigen Werts. Die konservative Export-Sperre bei mehrfachen Query-Service-Zuordnungen bleibt erhalten; der Bericht unterscheidet, ob dahinter aktive Aussagen, veraltete Aussagen oder ein verzögerter Index stehen.

## Gesamten niedersächsischen Bestand prüfen

Mit `flussdiagramme-catchments --all --audit-only` kann zuerst ein eigenständiger GKZ-Prüflauf über alle aktuellen Gewässer und den gesamten amtlichen NLWKN-Bestand erfolgen. Anschließend verwendet `--audit dist-germany/catchments-report.json` dessen bestätigte Belege und Prüfkandidaten statt des Einzugsgebietsindex. Importierte Polygone sind dafür nicht erforderlich. Der Export überprüft jeden Beleg weiterhin selbst; reine Namenstreffer bleiben unbestätigt. Ablauf und vollständige Befehle stehen in [catchment-batch.md](catchment-batch.md).

## OSM-Relation am Wikidata-Item ergänzen

Derselbe Exportlauf prüft zusätzlich **P402 (OpenStreetMap-Relations-ID)** für die Gewässerkandidaten des Imports beziehungsweise GKZ-Audits. Diese Prüfung ist unabhängig von der amtlichen GKZ-Bestätigung: Eine fehlende Kennzahl oder abweichender amtlicher Name verhindert allein keine nachgewiesene Relationsverknüpfung.

Für eine automatische Ergänzung muss genau eine Relation unter den exakten OSM-Objekten des Kandidaten stehen. Ihre gespeicherten OSM-Tags im zugehörigen `rivers/<ID>/river.json` müssen `wikidata=<betrachtetes Item>` bestätigen. Deshalb müssen die Gewässer-JSONs weiterhin im Buildordner vorhanden sein. Mehrere Relationen, fehlende Identitätsbelege, widersprüchliche OSM-Identitäten, andere P402-Werte, unbekannte beziehungsweise veraltete Aussagen sowie die Zuordnung derselben Relation an weitere Wikidata-Items werden zur Prüfung zurückgestellt. Ways werden niemals als P402 exportiert. Aktive, passende Aussagen erzeugen keine Duplikate; bestehende Aussagen werden weder ersetzt noch gelöscht.

Die gemeinsame QuickStatements-Datei enthält jetzt fehlende **P3866- und P402-Ergänzungen**. P402 erhält die konkrete OSM-Relations-URL als Referenz und das Datum der Prüfung als Abrufdatum. P3866 behält seine amtlichen Belege. Es erfolgen weiterhin keine Schreibzugriffe auf Wikidata.

Zusätzlich entsteht bei `--review gkz-review.csv` automatisch **`gkz-review.relations.csv`** mit Relations-ID, aktuell gelesenen P402-Werten, Status, Ursache, anderen zugeordneten Items und Handlungshinweis. Mit `--relations-review anderer-pfad.csv` lässt sich der Pfad ändern. Die P402-Zusammenfassung wird separat im Terminal ausgegeben. Alle Exportpfade müssen unterschiedlich sein und außerhalb des Buildordners liegen.

Der bisherige Aufruf genügt; nach Aktualisierung der Installation den Export erneut ausführen. Ein PBF-Neudownload ist dafür nicht erforderlich, solange die gespeicherten OSM-Relationszuordnungen aktuell sind.

## Konfliktkategorien und Reihenfolge

Der Markdown-Bericht gruppiert Prüfzeilen nach GKZ und sortiert die Gruppen nach der höchsten enthaltenen Prüfpriorität. Die CSV ergänzt `conflict_categories`, `priority` und `diagnostic_details` mit Beleg und konkretem Prüfauftrag. Status und automatische Importfreigabe werden dadurch nicht verändert.

| Kategorie | Priorität | Auslöser / Prüfauftrag |
| --- | --- | --- |
| `value_mismatch` | P1 | Importwert fehlt unter den aktiven Wikidata-Kennzahlen; OSM, amtlichen Datensatz und Originalregister vergleichen. |
| `object_identity_hint` | P1 | Bauwerksbegriff in Wikidata-Name/Beschreibung; Item-Typ und OSM-Tags prüfen. |
| `duplicate_hint` | P1 | Gleicher deutscher Name und gleiche aktive Kennzahl; Identität mit Relation, Verlauf, Position und Artikeln prüfen. |
| `section_hint` | P2 | Abschnitts-/Armbegriff oder P403-Verbindung zwischen beteiligten Items; Namenswechsel und Zufluss abgrenzen. |
| `shared_code` | P2 | Mehrfachzuordnung ohne genaueren Beleg; Geltungsbereich je Item klären. |
| `evidence_review` | P2 | Andere fehlende oder widersprüchliche Belege. |
| `redirected_item` | P3 | Weiterleitung durch zusätzliche Wikibase-Abfrage bestätigt; alten OSM-Verweis prüfen. |
| `stale_data` | P3 | Nur veraltete Aussage oder aktuell unbestätigter Query-Service-Treffer; Datenstand prüfen. |

Ein Fall kann mehrere Kategorien haben. Bauwerks-, Abschnitts- und Dublettenhinweise sind ausdrücklich Hypothesen; sie beweisen keine Objektidentität und erlauben weder automatisches Zusammenführen noch Löschen. Mehrfachzuordnungen ohne passende Hinweise bleiben ungeklärt. Der Bericht verlinkt die konkreten OSM-Prüfobjekte und behält amtliche Quellen und aktuelle Aussagewerte bei.

Weiterleitungen werden nur für fehlend gelieferte IDs nachgelesen. Die ursprünglichen Export-IDs bleiben unverändert; aus einer Weiterleitung wird keine automatische Ergänzung am Zielitem abgeleitet. Reine amtliche Namenstreffer werden als unbestätigte Alternative ausgegeben, nicht als Auftrag zum Kennzahlwechsel. Für diese Ausgabe genügt nach Aktualisierung der Installation ein neuer Exportlauf mit dem bisherigen Befehl; kein Gewässer-Neurendern nötig.

## Amtliche Belege ohne JSON lesen

Jeder Prüfobjekt-Abschnitt im Markdown-Bericht enthält eine Tabelle mit gespeicherter OSM-Kennzahl (`ref:fgkz`), vorgeschlagenem Wert, aktuell abgefragten aktiven Wikidata-Werten, amtlichem Gewässernamen, Gebietskennzahl (`gkz`), Gewässerkennzahl (`gwz`), Abschnitt (`gew_abschn`), Datensatz-ID (`objectid`) und Abrufdatum. Der Quellenlink bleibt direkt darunter erhalten. Die amtlichen Felder stammen unverändert aus den gespeicherten Kandidatenbelegen; die vorgeschlagene Kennzahl ersetzt niemals ein fehlendes amtliches Attribut. Diese Darstellung erfordert keine zusätzlichen Netzabfragen.

Die CSV ergänzt dieselben Angaben als `osm_codes`, `official_gkz`, `official_gwz`, `official_section`, `official_object_id` und `active_values`. `wikidata_values_available` unterscheidet eine vollständig gelesene Aussagegruppe von einem nicht verfügbaren Item. `existing_values` behält weiterhin auch veraltete Aussagen; `active_values` enthält ausschließlich nicht veraltete Aussagen, auch unbekannte beziehungsweise ausdrücklich fehlende Werte als Prüfhinweis.

Fehlende gespeicherte Attribute werden ausdrücklich gekennzeichnet. Ein leerer Abschnitt wird als „nicht angegeben / nicht gespeichert“ dargestellt. Bei Altimporten lässt sich ein verlorenes Attribut nur durch erneuten Import der amtlichen Rohdaten wiederherstellen. Für vorhandene vollständige Belege genügt ein neuer GKZ-Export nach Aktualisierung der Installation; kein PBF-Neubuild nötig. Die Tabellen ändern weder Konfliktstatus noch QuickStatements-Freigabe.


## Wikidata-Weiterleitungen und OSM-Korrekturvorschläge

Der Live-Abgleich löst weitergeleitete IDs über `wbgetentities` mit
`redirects=yes` auf und lädt die Aussagen des kanonischen Ziel-Items nach.
Führen die importierte Kennung, weitere OSM-Wikidata-Tags und die gefundenen
Kennzahl-/Relationszuordnungen nachweislich auf dieselbe Identität, erscheint
`warning` mit dem Grund `wikidata_redirect` statt eines allein durch die
verschiedenen Schreibweisen ausgelösten Konflikts. Beispiel: Abbe,
`Q89820404 → Q35654791`.

Die Warnung erhält die ursprüngliche ID und nennt das Weiterleitungsziel.
Soweit ein konkreter OSM-Tag in den gespeicherten Gewässerdaten nachgewiesen ist,
enthält sie den Vorschlag mit OSM-Objekttyp, ID, Tag, altem und neuem Wert:
`relation/3809684: wikidata=Q89820404 → wikidata=Q35654791`.
Semikolonlisten können auf das gemeinsame kanonische Ziel reduziert werden.
Bei älteren Importen wird diese Tag-Provenienz gezielt aus den exakt zugeordneten
OSM-Objekten im vorhandenen Modell ergänzt; Namen dienen nicht zur Zuordnung.

Die CSV-Dateien enthalten zusätzlich `canonical_wikidata_id`,
`wikidata_redirects` und `osm_replacements`. Der zugehörige P402-Relationsabgleich
berücksichtigt die Weiterleitung ebenfalls. Die Admin-Konsole zeigt die Zeilen
als **Warnung** unter **Prüfbedarf** an, einschließlich Korrekturtext,
OSM-Verknüpfungen und Link zum Weiterleitungsziel.

Weiterleitungen werden ausschließlich für diesen Online-Abgleich aufgelöst;
OSM-Tags, Modell-/Katalogkennungen und Wikidata werden nicht automatisch geändert.
Es entstehen dafür keine QuickStatements. Unterschiedliche kanonische Items,
widersprüchliche Kennzahlen/Aussagen, nicht verfügbare Ziel-Items oder unzureichende
sonstige Belege behalten ihren bisherigen blockierenden Status. Zyklen und
ungültige Weiterleitungsziele gelten nicht als Identitätsnachweis.

Zum Erzeugen der Warnungen genügt ein neuer GKZ-Prüflauf; ein PBF-Neubuild ist
dafür nicht erforderlich. Bereits erzeugte CSV-Berichte werden nicht rückwirkend
umgeschrieben. Nach einer manuellen OSM-Korrektur die lokalen Gewässerdaten
aktualisieren und anschließend erneut abgleichen.
