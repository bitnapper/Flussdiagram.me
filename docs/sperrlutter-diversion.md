# Durchgängiges Quellgewässer einer Ableitung (#743)

Ein durchgehend identifiziertes Fließgewässer kann am Start einer Ableitung
gleichzeitig als Zu- und Abfluss auftreten. Liegen beide gerichteten Anschlüsse
am selben Quellknoten, gehören zur selben OSM-Wasserlaufrelation, tragen denselben
Namen und liegen auf gegenüberliegenden Seiten, wird diese Relation als
Quellgewässer (`source_donor`) übernommen. Mehrere ausgehende Ways derselben
Relation bleiben ein Quellgewässer. Bei mehreren möglichen Relationen oder
widersprüchlichen Seiten erfolgt keine Auswahl. Gleiche Namen allein genügen nicht.

Ein dort nachgewiesenes Becken bleibt als Wasserfläche erhalten; es verhindert
die Erkennung des durchgängigen Quellgewässers nicht mehr. Die übernommenen
Anschlussäste werden durch die bestehende durchgängige Quellgewässerdarstellung
ersetzt. Benannte Quellflussbildungen und explizite Terminalkontexte behalten
ihre bisherigen Auswahlregeln. Python und der vollständig native Modellaufbau
verwenden dieselben Bedingungen.

Ein Damm, der nur mit dem Ufer einer Wasserfläche verbunden ist, wird nicht
mehr über diese Fläche auf den Lauf projiziert, wenn der Lauf dort mündet.
Der Damm des aufnehmenden Sees ist damit kein Ereignis des einmündenden Bachs.
Direkte Schnittpunkte mit dem Hauptlauf und die bisherige Zuordnung an
tatsächlich durchflossenen Wasserflächen bleiben erhalten.

Die Odertalsperre bleibt als aufnehmende Wasserfläche sichtbar. Ihre vorhandene
terminale Passage stellt sie bereits dar; eine zusätzliche zweite Seeform wird
wie bisher vermieden.

`tests/fixtures/sperrlutter_diversion_743.json` enthält einen reduzierten
OSM-Auszug vom 22. November 2026: Ableitung (Relation 21416416), die direkt am
Quellknoten anschließenden Sperrlutter-Ways (Relation 2388485), Becken, aufnehmende
Odertalsperre und deren entfernter Damm. Die Relation der Sperrlutter ist dabei auf
die getesteten Anschlüsse reduziert. Quelle: OpenStreetMap API, © OpenStreetMap
Mitwirkende, ODbL. Die Tests prüfen das vollständige Python-/Rust-Modell und
beide SVG-Ausgabepfade, ergänzt um synthetische Gegenbeispiele.

Bestehende Modelle benötigen **„Aus PBF neu berechnen“**. Ein bloßes Neuzeichnen
des gespeicherten SVG-Modells ändert die hydrologischen Zuordnungen nicht.
