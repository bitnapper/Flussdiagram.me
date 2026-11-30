# Durchflossene Seen und Stauseen für Wikidata prüfen

Der Export prüft gespeicherte Flussmodelle auf fehlende Aussagen zu
[See im Flusslauf (P469)](https://www.wikidata.org/wiki/Property:P469).

```sh
python3 -m riverfahrplan.wikidata_passages dist-dach/site/rivers/Q701512/river.json \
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
