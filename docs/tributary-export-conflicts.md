# Konflikte beim Nebenfluss-Export

Die Gewässeridentität wird anhand eindeutiger vorhandener Wikidata-IDs geprüft.
Abweichende `name`-/`alt_name`-Varianten wie Uffe/Sachsengraben blockieren diese
Identität nicht. Übereinstimmende Namen können widersprüchliche QIDs dagegen
nicht auflösen. Die Namensanzeige bevorzugt den ausgewählten Relationsnamen.

Koordinaten werden als Abstand verglichen. Ohne gültige Genauigkeitsangabe
gilt eine numerische Toleranz von 0,02 m. Mit positiver, endlicher Wikidata-
`precision` gilt die halbe Diagonale der angegebenen Winkel-Rundungszelle,
höchstens jedoch 5 m. Das ist eine begrenzte Rundungstoleranz, kein Beweis für
die hydrologische Identität nahe beieinanderliegender Mündungen. Bestehende
Koordinaten werden niemals ersetzt.

Die Kilometerangabe P2148 gehört ausschließlich an die P974-Aussage des
aufnehmenden Gewässers: Sie misst dort die Entfernung zur Mündung dieses
Gewässers. Die P403-Aussage des Nebenflusses erhält keine Kilometerangabe.
Bereits vorhandene P2148-Qualifikatoren an P403 werden nicht automatisch
gelöscht; früher importierte Angaben müssen separat geprüft und entfernt werden.

Eine abweichende Zuflussseite P3871 darf bei P974 ausschließlich eine fehlende
Kilometerangabe P2148 passieren lassen, wenn eine einzige aktive P403-Aussage
zum selben aufnehmenden Gewässer genau eine passende Mündungskoordinate
enthält. Der Export kennzeichnet dies als Teilergänzung und nennt weiterhin
den Seitenkonflikt. Er ergänzt weder die Seite noch Quellen: Quellen gelten
für die ganze Aussage und sollen den ungeklärten Qualifikator nicht bestätigen.

Abweichende, mehrdeutige oder unbekannte Mündungsangaben blockieren auch die
Ergänzung der umgekehrten P974-Aussage. Fehlt eine bestehende P403-Aussage ganz,
bleibt der bisherige Export neuer, lokal belegter Aussagen möglich. Eine
Teilergänzung bei Seitenkonflikt braucht dennoch die genannte Bestätigung.

Der Review nennt alle geprüften Qualifikatorkonflikte mit vorhandenen und
berechneten Werten, bei vergleichbaren Koordinaten zusätzlich Abstand und
Toleranz. Ein Link führt zum verwendeten OSM-Mündungsknoten. Der Status
`ready` kann eine ausdrücklich gekennzeichnete Teilergänzung sein; maßgeblich
sind `added_qualifiers` und `added_references`, nicht die vollständige Liste
der Sollwerte. Nach der Teilergänzung bleibt der ungelöste Konflikt beim
nächsten Export als `review` sichtbar.
