# Anforderungen an Diagramm und Labelplatzierung

Dieses Dokument sammelt die bisher im Projekt vereinbarten Anforderungen an die Darstellung. Es beschreibt den **Sollzustand**, nicht den Nachweis, dass der aktuelle Renderer bereits alle Punkte erfüllt. Ein bestandener Test oder ein geschlossener PR ersetzt die Prüfung des sichtbaren Ergebnisses nicht.

Die Nummern sind dauerhafte Referenzen für Ergänzungen, Issues und Reviews. Neue Anforderungen erhalten neue Nummern; bestehende Nummern werden nicht umnummeriert. Abweichungen und offene Entscheidungen sollen ausdrücklich dokumentiert werden, statt stillschweigend bisherige Regeln zu ändern.

## Prioritäten

1. Der Hauptlauf, seine Richtung und die Reihenfolge der Objekte müssen fachlich stimmen.
2. Anschlüsse müssen die tatsächliche Topologie ausdrücken.
3. Symbole und Labels müssen eindeutig zugeordnet und ohne Überlagerungen lesbar sein.
4. Erst danach werden Breite, Kompaktheit und optische Details optimiert.

Layoutabstände sind schematisch. Sie dürfen weder Gewässerlängen noch Kilometerwerte oder Objektfolgen verändern.

## Hauptlauf und Objektpositionen

| Nummer | Anforderung |
|---|---|
| G01 | Die Gewässerlänge ist die kürzeste Verbindung von Quelle zu Mündung innerhalb des identifizierten Hauptlaufs. Seitenläufe und fremde Gewässer dürfen die Länge nicht verkürzen oder verlängern. |
| G02 | Kilometerwerte beziehen sich auf die Entfernung zur Mündung entlang dieses Hauptpfads: Mündung = 0 km. |
| G03 | Die Reihenfolge von Ereignissen, Anschlüssen sowie Ein- und Austritten aus durchflossenen Gewässerflächen muss der Reihenfolge auf dem Hauptpfad entsprechen. |
| G04 | Objekte dürfen nicht durch die schematische Platzierung auf die falsche Seite einer Staumauer oder in eine Gewässerfläche verschoben erscheinen. Ein Symbol bleibt an seinem fachlichen Anker; eine nötige Labelverschiebung darf diese Zuordnung nicht verfälschen. |
| G05 | Gleiche OSM-Knoten beziehungsweise dieselbe tatsächliche Position auf dem Hauptlauf sind gemeinsame Anker. Unterschiedliche Positionen werden nicht zusammengelegt, nur weil ihre gerundeten Kilometertexte gleich sind. |
| G06 | Widersprüchliche Fließrichtungen müssen als QA-/Debug-Befund erkennbar sein. Das Layout darf sie nicht durch eine optisch plausible Darstellung verdecken. |

## Anschlüsse und Gewässeridentität

| Nummer | Anforderung |
|---|---|
| A01 | Am Hauptlauf erscheinen die unmittelbar angeschlossenen Gewässer. Unternebenflüsse dürfen nicht als direkte Nebenflüsse des Hauptlaufs ausgegeben werden. |
| A02 | Ein Seitenlauf benötigt einen nachgewiesenen Abzweig und eine Rückverbindung über denselben zusammenhängenden Gewässerlauf. Eine einzelne Verbindung oder ein kreuzendes Gewässer genügt nicht. Fremde Wege dürfen nicht zu einem künstlichen Seitenlauf zusammengesetzt werden. |
| A03 | Wird ein Kanal aus einem Fluss ausgeleitet und mündet später wieder in diesen, ist der Fluss im Kanaldiagramm Quell- und Mündungsgewässer. Er darf dort nicht zusätzlich als durchgehender Seitenkanal erscheinen. Im Flussdiagramm kann der Kanal dagegen ein Seitenkanal sein. |
| A04 | Ein Gewässerwechsel ohne weiteren Zu-/Abfluss am gemeinsamen Anschluss wird als direkte Fortsetzung auf der Hauptachse dargestellt. Das gilt symmetrisch am oberen und unteren Ende. Der Name beziehungsweise die Identität des Gewässers darf wechseln. |
| A05 | Eine Ausleitung aus einem weiterführenden Quellgewässer oder eine Einmündung in ein bereits oberhalb bestehendes Zielgewässer bleibt ein seitlicher Anschluss. Sie darf nicht allein aufgrund gleicher Namen, räumlicher Nähe oder einer kurzen Strecke zur Fortsetzung werden. |
| A06 | Zusammenflüsse mehrerer Quellgewässer bleiben als solche erkennbar. Bei einem gemeinsamen Mündungsanschluss darf ein weiterer Zufluss nicht über das Mündungsgewässer gezeichnet werden; die Anschlussarme müssen getrennt lesbar sein. |
| A07 | Dasselbe Quell- oder Mündungsgewässer darf nicht zusätzlich als zweiter Arm mit zweitem Label erscheinen. Die Deduplizierung muss anhand der Identität und des Anschlusses erfolgen, nicht anhand des Namens allein. |
| A08 | Ein vorhandenes eigenes Diagramm muss über den sichtbaren Gewässeranschluss erreichbar sein, auch ohne Wikidata-Eintrag. Q-, OSM-Relations- und OSM-Way-Identitäten sind zu berücksichtigen. Layoutbedingtes Zusammenfassen eines Arms darf dessen Link nicht verlieren. |
| A09 | Eine Darstellung darf keine nicht nachgewiesenen Verbindungen suggerieren. Bei unklarer Topologie ist ein nachvollziehbarer QA-Befund erforderlich; ein erfundener Seitenarm ist kein zulässiger Ersatz. |
| A10 | Geometrie, die nur für das Karten-Highlighting benötigt wird, soll im Diagramm ausdrücklich ignoriert werden, sofern sie keinen sauber nachgewiesenen Seitenlauf bildet. |

## Kilometerangaben und Labels

| Nummer | Anforderung |
|---|---|
| L01 | An einem gemeinsamen Anschlusspunkt beziehungsweise einer gemeinsamen Ereignisposition soll genau eine Kilometerangabe stehen. Das gilt unabhängig von Ereignisart, Objektart und Layout, beispielsweise für Quelle und Staumauer oder Wehr und kreuzendes Gewässer. |
| L02 | Bei zusammengefassten Kilometerangaben bleiben alle erforderlichen Namen, Symbole, Informationen und Interaktionsmöglichkeiten erhalten. Entfernt wird die redundante Zahl, nicht das Objekt. |
| L03 | Gehört die Kilometerangabe bereits zu einem sichtbaren Anschlusslabel, soll daneben kein zusätzlicher alleinstehender Kilometertext für denselben Punkt erscheinen. Wird das tragende Label ausgeblendet, muss die Angabe an einem verbleibenden sichtbaren Label erhalten bleiben. |
| L04 | Kilometertexte stehen auf der Innenseite ihrer Labels, also näher am Hauptlauf. Bei einem linken Label steht die Zahl zum Hauptlauf hin rechts, bei einem rechten entsprechend links. |
| L05 | Alleinstehende Kilometerlabels sollen auf derselben inneren Ausrichtung stehen, soweit keine Kollision eine abweichende Platzierung erfordert. Insbesondere nutzt die 0-km-Marke dieselben Ausrichtungs- und Abstandsregeln wie die darüberliegenden Punktlabels. |
| L06 | Kein Label darf das zugehörige Symbol oder einen Gewässerverlauf überdecken. Labels dürfen sich weder untereinander noch mit anderen Symbolen, Anschlussarmen oder Gewässerflächen überlagern. Gedrehte Texte und mehrzeilige Texte zählen mit ihrer vollständigen sichtbaren Fläche. |
| L07 | Labels sollen in der Nähe ihres Ankers bleiben. Mehr Platz zwischen Diagrammpositionen oder ein geeigneter Umbruch ist einem weit abseits platzierten Label vorzuziehen. Falls eine Verschiebung nötig ist, muss die Zuordnung eindeutig bleiben, gegebenenfalls durch eine Verbindungslinie. |
| L08 | Bereits gute, kollisionsfreie Platzierungen sollen bei einer lokalen Korrektur möglichst erhalten bleiben. Bei einer Doppelung wird eine geeignete vorhandene Platzierung übernommen; am Oderteich ist dies die linke 7,2-km-Angabe. |
| L09 | Für schräg dargestellte Zu- und Abläufe liegen die zugehörigen Labels außerhalb ihres äußeren Endpunkts und sind im gleichen Winkel ausgerichtet. Abflüsse sind nach unten gerichtet; ihre Texte und Linien benötigen ebenfalls Kollisionsprüfung. |
| L10 | Labels der Quellgewässer sind die Ausnahme von der Schrägstellung: Sie bleiben waagerecht. Das gilt sowohl für mehrere Quellgewässer als auch für eine direkte Fortsetzung am oberen Ende. |
| L11 | Bei einer direkten Fortsetzung liegen die waagerechten Gewässerlabels neben der Fortsetzung, nicht auf ihr. Kilometerangaben dürfen am Übergang nicht erneut erscheinen. |
| L12 | Ein nötiger Umbruch muss beim Platzbedarf berücksichtigt werden. Der Geviertstrich ist ein gewünschter möglicher Umbruchpunkt; die genaue verbindliche Umbruchregel ist unten noch offen. |
| L13 | Brücken dürfen in der Infobox als „Brücke“ bezeichnet werden. Im Diagrammlabel soll „Brücke“ nicht als allgemeines Präfix vor dem Namen stehen. |

## Geometrie, Lesbarkeit und Interaktion

| Nummer | Anforderung |
|---|---|
| V01 | Im Metro-Layout werden Zu-/Abflüsse und Seitenlaufanschlüsse kompakt schräg dargestellt. Die dafür erforderliche zusätzliche Höhe muss eingeplant werden. Kürzere Anschlussarme sind zulässig; sie dürfen die Topologie nicht verschleiern. |
| V02 | Kurze Nebenläufe von Nebenläufen sollen nicht dieselbe große seitliche Ausdehnung wie direkt am Hauptlauf liegende Seitenarme erzwingen. Verschachtelung und örtlicher Platzbedarf sind zu berücksichtigen. Die genaue Größenregel bleibt offen. |
| V03 | Seitenläufe und Nebenflüsse liegen hinter dem Hauptlauf; Ereignissymbole liegen darüber. Die Ebenenfolge darf bei einer Layoutänderung keine neuen Linienartefakte oder überdeckten Symbole erzeugen. |
| V04 | Fließrichtungs-Chevrons müssen gut erkennbar sein, insbesondere im Darkmode. Sie füllen die vorgesehene Gewässerbreite ohne zusätzlichen Rahmen; ihre Richtung muss zur fachlichen Fließrichtung passen, auch an Quell- und Mündungsanschlüssen. |
| V05 | Unterirdische Abschnitte müssen in Hell- und Darkmode erkennbar sein. Relevante Tags auf den Ways sind auch dann zu berücksichtigen, wenn die Relation selbst nicht als Tunnel gekennzeichnet ist. |
| V06 | Existierende Luft-/Bergwerksschächte am relevanten Verlauf sollen dargestellt werden, auch wenn nur der zugehörige Wasserweg Relationsmitglied ist. Ein disused-Tag allein darf ein weiterhin existierendes Objekt nicht unsichtbar machen; mineshaft_type kann die Darstellung unterscheiden. |
| V07 | Die Breite soll unnötiges horizontales Scrollen vermeiden. Kompaktheit darf jedoch nicht durch Überlagerungen, abgeschnittene Labels oder fachlich falsche Anschlüsse erkauft werden. Ein verbindlicher Zielviewport ist noch offen. |
| V08 | Sichtbares Label, zugehöriger Arm und Interaktionsfläche müssen zusammenpassen. Links, Tooltips, Highlighting und Tastaturzugang dürfen durch das Zusammenfassen oder Verschieben von Labels nicht verloren gehen. |
| V09 | Hell-/Darkmode sowie eingebettete und exportierte SVGs müssen die geplante Ausrichtung tatsächlich anzeigen. CSS darf SVG-Positionierung und text-anchor nicht unbeabsichtigt überschreiben. Fonts müssen lokal verfügbar sein; ihre tatsächliche Textbreite ist bei der Prüfung relevant. |

## Generische Umsetzung und Prüfung

| Nummer | Anforderung |
|---|---|
| Q01 | Fachliche Klassifikation und Labelentscheidung dürfen nicht von einem bestimmten Layout abhängen. Geltende Anforderungen sind in metro, compact und wide sowie in uniformer und proportionaler Vertikalskalierung zu prüfen. Layouts dürfen unterschiedliche Geometrie haben, aber nicht unterschiedliche Topologie oder mehrfach ausgegebene Kilometer. |
| Q02 | Ein Fix darf andere bereits korrekte Fälle nicht verschlechtern. Hauptlauf, Reihenfolge, Anschlussidentitäten und Kilometerwerte sind bei einem reinen Placement-Fix unverändert zu lassen. |
| Q03 | Prüfungen müssen das sichtbare Ergebnis einschließlich eingebettetem/externem CSS berücksichtigen. Ein korrektes XML-Attribut allein beweist keine korrekte Darstellung. |
| Q04 | Regressionstests müssen neben dem Fehlerfall passende Gegenfälle abdecken: mehrere Zuflüsse, weiterführendes Elterngewässer, verschiedene Positionen mit gleichem gerundetem Kilometerwert, ausgeblendete Labels und benannte Ereignisse an gemeinsamen Punkten. |
| Q05 | Vor einer Änderung sind Umfang und betroffene Regeln klar zu benennen. Größere Umbauten oder neue Optionen werden nicht stillschweigend Teil einer lokalen Korrektur. Unnötige Komplexität ist zu vermeiden. |

## Referenzfälle für die Sichtprüfung

| Fall | Besonders relevante Anforderungen |
|---|---|
| Rehberger Graben / Oderteich (Q2138905) | Quelle und Staumauer: ein Kilometertext, beide Informationen erhalten; gute linke Platzierung beibehalten. L01–L08, V09. |
| Rehberger Graben / Gesehr Wasserlauf (Q141638649; zuvor R3019351) | Direkte Fortsetzung in beiden Perspektiven, Links ohne Wikidata, 0 km neben dem Strang und in Flucht mit dem vorherigen Punktlabel. A04, A07–A08, L01–L11. |
| Eckergraben (OSM-Relation 15704005) | Ecker als Quellfluss, Oker als Mündungsfluss; kein durchgängiger Ecker-Seitenlauf im Kanaldiagramm; Richtung und Labels an den Anschlüssen. A03, A08, L06–L10, V04. |
| Rhumekanal in Northeim (zuvor W202939662) | Rückkehrender Kanal: Rhume nicht als Seitenkanal des Kanals; beiden Anschlüssen ihre richtige Rolle geben. A03, A09. |
| Oker und Röthenbach (OSM-Relation 16863031) | Mehrere Quellgewässer sowie zusammenhängender Zusammenfluss; auf Seiten eines Quellgewässers dürfen weiterer Zufluss und Zielgewässer nicht übereinanderliegen. A06–A07, L06, L10. |
| Große Söse / Morgenbrodstaler Graben | Kreuzung beziehungsweise einzelner Anschluss darf keinen erfundenen rückkehrenden Seitenarm ergeben; Wehr und Gewässer am gleichen Punkt teilen die Kilometerangabe. A02, A09, L01–L03. |
| Oder / Oderteich (Q445057) | Ereignisreihenfolge und Zuordnung zur Gewässerfläche/Staumauer müssen dem Hauptpfad entsprechen. G01–G05. |
| Sieberstollen / Grünhirscher Stollen (OSM-Relationen 3409489 und 3412383) | Unterirdische Abschnitte, Schächte und Richtung in beiden Farbschemata lesbar. V04–V06. |

Diese Fälle sind Prüfbeispiele. Sie begründen keine Sonderbehandlung anhand von Namen oder IDs.

## Noch festzulegen

Die folgenden Punkte sind keine bereits beschlossenen zusätzlichen Funktionen:

| Nummer | Offene Entscheidung |
|---|---|
| O01 | Welcher Bildschirm beziehungsweise welche nutzbare Diagrammbreite ist der verbindliche Zielwert für V07? Wie soll mit sehr langen Namen umgegangen werden, wenn Verkleinern oder Umbrechen nicht genügt? |
| O02 | Soll der Umbruch nach dem Geviertstrich bei Platzmangel verpflichtend sein, oder ist er nur die bevorzugte Möglichkeit? Wie viele Textzeilen sind akzeptabel? |
| O03 | Welche seitliche Größenregel und Mindestlänge soll für kurze verschachtelte Nebenläufe gelten? Bisher ist die geringere Ausdehnung vereinbart, kein konkreter Faktor. |
| O04 | Welche Mindestabstände zwischen Text, Symbolen und Gewässerlinien sowie welche maximale Entfernung eines Labels vom Anker sollen verbindlich werden? Es gibt bisher keine gemeinsam festgelegten Pixelwerte. |

## Ergänzungen und Korrekturen

Neue Hinweise können beispielsweise so ergänzt werden:

- **Bezug:** L06 oder eine neue Anforderung.
- **Beispiel:** Gewässer-ID, Screenshot und verwendetes Layout.
- **Ist:** Was ist sichtbar falsch?
- **Soll:** Welche Anordnung wird erwartet?
- **Gegenfall:** Welche bisher richtige Darstellung darf sich dabei nicht ändern?

Die Anforderungsliste ist die gemeinsame Grundlage. Eine spätere bewusste Änderung einer Regel wird hier mit Begründung festgehalten und in den zugehörigen Tests nachvollzogen.

## Verwandte Dokumentation

- [Metro-Layout](metro-layout.md)
- [Quell- und Mündungsanschlüsse](terminal-connections.md)

Diese Dokumente beschreiben Nutzung beziehungsweise bestehende Mechanismen; diese Anforderungsliste beschreibt deren angestrebtes Verhalten.
