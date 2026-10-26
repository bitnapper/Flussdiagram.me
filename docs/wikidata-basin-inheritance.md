# Einzugsgebiet im Wikidata-Export (#498)

Der bestehende Nebenfluss-QuickStatements-Export ergänzt fehlendes P4614 aus dem
aufnehmenden Gewässer. P4614 ist die Einzugsgebiets-Zuordnung als Wikidata-Objekt,
nicht die Fläche P2053. Mit `--recursive` werden die vorhandenen lokalen
Gewässermodelle mehrstufig ausgewertet, auch über OSM-only-Zwischenmodelle.
Die Neuanlage-Vorschläge im Import-Helfer erhalten dieselbe Zuordnung für
natürliche direkte Zuflüsse ohne eigene Wikidata-ID.

Es werden nur belegte Zuflussanschlüsse mit `river` oder `stream` übernommen.
Kanäle, Gräben, Drains, Tunnel/Stollen, Untergrundäste, unbekannte Gewässertypen,
QA-problematische Anschlüsse und widersprüchliche Mündungsangaben stoppen die
Weitergabe. Die Prüfung ist bewusst konservativ: Auch ein unterirdischer
natürlicher Verlauf muss manuell geprüft werden. Ein blockierter Kanal leitet
keine vom Elterngewässer geerbte Zuordnung an seine eigenen Zuflüsse weiter.

Eine vorhandene eindeutige P4614-Angabe am Kind bleibt erhalten und bildet den
Ausgangspunkt für dessen weitere Zuflüsse. Vorhandene mehrdeutige, unbekannte,
qualifizierte oder ausschließlich verworfene Angaben werden nicht ersetzt.
Mehrere aufnehmende Gewässer oder mehrere Anschlussstellen erzeugen keine
automatische Zuordnung. Die Traversierung terminiert auch bei Zyklen.

Die erzeugten Aussagen sind abgeleitete Vorschläge zur manuellen Prüfung.
Als Quelle wird das Wikidata-Gewässer mit der ursprünglichen P4614-Angabe
angegeben. Der Export schreibt niemals direkt nach Wikidata. P403/P974/P200
und die hydrologischen Modelle werden durch diese Ergänzung nicht verändert.

Tests decken natürliche und künstliche Zuflüsse, rekursive Vererbung,
spezifischere Bestandswerte, Konflikte, OSM-only-Zwischenmodelle, Zyklen,
Neuanlagen und den nichtrekursiven CLI-Aufruf ab.
