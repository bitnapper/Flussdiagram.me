# Kanalausleitung mit Rückmündung

Die allgemeine, auch für andere Gewässertypen geltende Anschlussregel und
Wasserflächen auf internen Nebenläufen stehen in
[Quell- und Mündungsgewässer bei zurückkehrenden Nebenläufen](waterway-terminal-connections.md).

Ein Kanal, der aus einem Fluss ausgeleitet wird und weiter flussabwärts in denselben Fluss zurückkehrt, hat diesen Fluss als Quell- und Mündungsgewässer. Der verbindende Flussabschnitt erscheint nicht zusätzlich als durchgängiger Seitenlauf im Kanaldiagramm. Im Diagramm des Flusses bleibt der Kanal dagegen ein Seitenkanal. Die Klassifikation geschieht in der Hydrologie und gilt für alle SVG-Layouts.

Die Erkennung verlangt einen Hauptlauf aus `waterway=canal` und genau zwei Endknoten. Beide Enden müssen dieselbe externe Fluss- oder Bachrelation berühren. Deren geladene Hauptlauf-Ways müssen eine eindeutig gerichtete Verbindung zwischen den Enden sowie eine Fortsetzung vor der Ausleitung und hinter der Rückmündung belegen. Die Anschlussrelation darf keine Kanal-Hauptlauf-Ways enthalten und den Kanal nicht zusätzlich an Zwischenknoten berühren. Reine Namensähnlichkeit, Länge oder ungerichtete Erreichbarkeit genügen nicht. Stehende Gewässer an den Enden behalten ihre bisherige Behandlung.

Eine bestätigte Anschlussrelation legt die Reihenfolge der Kanalenden fest. Die Kanalgeometrie und der kürzeste Hauptpfad bleiben erhalten; Stationierungen, Ereignisse und Seitenzuordnung werden anschließend mit dieser Orientierung berechnet. Falsch gerichtete Kanal-Ways werden nicht still korrigiert oder in den Quelldaten verändert.

`reversed_main_way` und `mixed_main_way_direction` haben die QA-Schwere **error**. Sie nennen die betroffenen Ways und Hauptlaufknoten. Die normale Pipeline speichert diese Meldungen in `metadata.qa_findings`; die Website zeigt sie im Debug-Modus an. Widersprüchliche, unvollständige oder mehrdeutige Anschlussbelege stehen unter `uncertain_terminal_parent_connection`, ebenfalls mit Schwere **error** und konkreter Ursache. Eine unsichere Anschlussrelation wird nicht als bestätigter Seitenlauf über die vollständige Kanallänge veröffentlicht; separate Äste und Zwischenkontakte werden nicht pauschal entfernt.

## Vorhandene Daten neu auswerten

Ein vorhandenes `river.json` enthält bereits die alte hydrologische Klassifikation. Ein reiner SVG-Neurender mit `--river-json-input` kann sie deshalb nicht reparieren. Der Kanal muss aus OSM-Rohdaten beziehungsweise dem vorhandenen PBF neu ausgewertet werden. Für eine isolierte Kontrolle kann der Regional-Build mit `--wikidata-id W202939662` und einem **separaten** Ausgabeordner aufgerufen werden; ein gefilterter Build ist kein sicherer Ersatz für den vollständigen veröffentlichten Katalog:

```sh
flussdiagramme-regional-build \
  --pbf-input var/pbf/niedersachsen-latest.osm.pbf \
  --wikidata-id W202939662 \
  --wikidata-id Q521276 \
  --output dist-rhumekanal-check
```

Die Kennung `W202939662` gilt für den alten Way-basierten Datenstand. In den am 4. Oktober 2026 abgerufenen OSM-Daten hat der Rhumekanal inzwischen die Relation `21484910` und Wikidata-ID `Q141637948`; bei diesen Daten stattdessen `--wikidata-id Q141637948` verwenden. Der Fix setzt keinen PBF-Neudownload voraus. Datenkorrekturen und neu angelegte Identitäten werden jedoch erst mit aktualisierten Eingangsdaten übernommen.

## Regressionen und Datenherkunft

Die Tests prüfen einen gerichteten und einen teilweise falsch gerichteten Kanal, die Gegenansicht im Flussdiagramm, normale Zuflüsse, Zwischenkontakte, mehrere Anschlussrelationen, fehlende Fortsetzungen, stehende Gewässer, die Regional-Auswahl und gespeicherte Debug-Fehler. Endanschlüsse werden in `compact`, `wide` und `metro` geprüft.

`tests/fixtures/rhumekanal_terminal_connections.json` enthält einen reduzierten OSM-Ausschnitt mit den tatsächlichen Kanal-Ways und der Rhume-Relation. Abruf: 2026-10-04, OpenStreetMap-API, Bereich 9.99,51.708,10.013,51.716; lange Rhume-Ways wurden außerhalb der Anschlüsse gekürzt, irrelevante Objekte und Relationsmitglieder entfernt. © OpenStreetMap-Mitwirkende, [ODbL](https://www.openstreetmap.org/copyright). Ein Test entfernt die neue Kanalrelation und kehrt gezielt Kanalabschnitte um, um den alten Way-basierten Fehlerfall reproduzierbar nachzubilden; diese Manipulation ist keine Behauptung über den aktuellen OSM-Datenstand.

### Kanalflächen sind keine stehenden Anschlussgewässer

`natural=water` mit `water=canal` beschreibt eine Kanalfläche. Wie `water=river` und `waterway=riverbank` darf sie nicht als stehendes Quell- oder Mündungsgewässer behandelt werden und blockiert die Anschlussgewässer-Erkennung nicht. Das gilt für geschlossene Ways und Multipolygone. Tatsächliche Seen, Teiche und Reservoirs behalten ihre bisherige Behandlung. Durchflossene Flächen bleiben als Abschnitte verfügbar; die Änderung betrifft die Quell-/Mündungszuordnung.

Der Rhumekanal-Test enthält außerdem die Fläche Way `505591770`. Deren Geometrie wurde am 2026-10-04 über `/api/0.6/way/505591770/full` ergänzt. Die Tags `natural=water`, `water=canal` stammen aus dem veröffentlichten alten `W202939662/river.json`; der aktuelle API-Abruf trägt bereits `water=river`. Dadurch bildet der Test ausdrücklich den alten Flächentyp ab. Mit dieser Fläche schlugen vor der Korrektur beide Rhumekanal-Regressionen fehl: Der Hauptlauf blieb falsch orientiert beziehungsweise der Quellfluss fehlte.

### Gegenansicht bei widersprüchlichen Kanalrichtungen

Im Diagramm des Anschlussflusses nutzt die Nebenlauf-Erkennung denselben belegten Zusammenhang. Eine vollständige, eindeutig identifizierte lineare Kanalkette zwischen zwei Hauptlaufknoten kann als Seitenkanal mit Ausleitung und Rückmündung dargestellt werden, obwohl einzelne Kanal-Ways falsch gerichtet sind. Dafür muss die gerichtete Anschlussrelation die Reihenfolge belegen und vor sowie hinter den Anschlüssen weiterlaufen. Die Kennung stammt aus einer Kanalrelation, einer expliziten Wikidata-Zuordnung oder dem bestehenden Verfahren für benannte, zusammenhängende Way-Komponenten. Der Name allein bestätigt keine Rückverbindung.

Die Ableitung verändert ausschließlich die temporären Kanten für die Klassifikation. Die gespeicherten OSM-Ways bleiben unverändert. Jeder widersprechende Way erscheint als `side_network_reversed_canal_way` mit Schwere **error**, seinen Knoten und der belegenden Anschlussrelation. Die Hauptlaufgeometrie und seine Kilometerberechnung werden nicht verändert. Fehlende Mitglieder, ausgeschlossene Transfer-Ways, zusätzliche Hauptlaufkontakte, verzweigte Kanalketten und unvollständige oder widersprüchliche Anschlussbelege erhalten diese abgeleitete Richtung nicht. Andere Gewässerrichtungen werden nicht umgedreht.
