# Durchflossene Seen und Stauseen für Wikidata prüfen

Der Export prüft gespeicherte Flussmodelle auf fehlende Aussagen zu
[See im Flusslauf (P469)](https://www.wikidata.org/wiki/Property:P469).

```sh
python3 -m flussdiagramme.wikidata_passages dist-dach/site/rivers/Q701512/river.json \
  --review-json oker-p469-review.json --quickstatements oker-p469.qs
```

Eine Ergänzung benötigt einen geschlossenen OSM-Gewässerumriss mit eindeutiger
Wikidata-Kennung. Ein- und Auslauf müssen verschiedene Uferknoten und Teil
eines im Modell lückenlos gespeicherten Hauptlaufabschnitts sein. Der Fluss
muss vor und nach der Passage weitergehen. Die Prüfung verwendet die
aktuellen OSM-Ways und Wikidata-Aussagen. Die QuickStatements enthalten die
genaue OSM-Way-Version und das Abrufdatum.

Der JSON-Bericht ist über `--report` im Admin-Interface verfügbar. Er enthält
die beiden Anschlussknoten, das OSM-Gewässerobjekt und die für dieses
Gewässer gelesenen P469-Ränge. Multipolygon-Relationen, fehlende Uferknoten,
veraltete passende Aussagen und ein widersprechender Wikidata-Mündungseintrag
kommen zur Prüfung. Weitere unterschiedliche Werte sind bei P469 zulässig.
Eine bereits vorhandene passende aktive Aussage erzeugt keine Exportzeile.
Der Befehl führt nur Lesezugriffe auf OSM und Wikidata aus.

Bei einem untergetauchten Auslauf kann eine eindeutig dem Hauptlauf
zugeordnete unterirdische Druckleitung mit `usage=penstock` den
Uferknoten ersetzen. Der aktuelle OSM-Weg muss dieselbe Wikidata-ID tragen
und genau am Auslauf mit dem nächsten Hauptlaufknoten beginnen. Einlauf
und durchgehender Hauptlauf bleiben Pflicht. Die Referenz enthält die
OSM-Versionen des Gewässerumrisses und der Druckleitung.
