# Optionales Metro-Layout

`--layout-preset metro` zeichnet kurze diagonale Anschlüsse im Winkel von 30°. `compact` bleibt der Standard, `wide` bleibt ebenfalls verfügbar. Die Auswahl funktioniert bei Einzelgewässern, beim erneuten Rendern gespeicherter River-JSON-Dateien und beim Regional-Build.

Zuflüsse führen von außen nach unten zum Gewässer, Abflüsse führen nach unten nach außen. Die Beschriftung beginnt am äußeren Anschlussende und läuft im selben Winkel nach außen. Linke Labels bleiben von links nach rechts lesbar. Die unterste Textbaseline folgt der unteren Längskante des Anschlusses; Winkel und Strichbreite bestimmen ihren Abstand. Metro-Labels verwenden sowohl in der Website als auch im eigenständigen SVG 16 px. Die Kilometerangabe steht auf der inneren Seite der Beschriftung. Lange Namen werden mehrzeilig dargestellt; ihre gedrehte Textfläche geht in die Abstands- und Breitenberechnung ein.

Seitlich angeschlossene Quellflüsse und durchlaufende speisende Gewässer stehen mit ihren Beschriftungen ebenfalls im Winkel von 30°. Das gilt sowohl für einzelne einmündende Bäche am Quellknoten als auch für den Quellfluss einer Ausleitung, etwa die Radau beim Hanggraben. Direkte Fortsetzungen bleiben in Verlängerung des Hauptlaufs. Quellflächen und die Gewässer eines Quellzusammenflusses behalten waagerechte Labels. Bauwerke und Kilometerlabels am Hauptlauf bleiben ebenfalls waagerecht. Sie werden zunächst auf Höhe ihres Ereignisses platziert; bei einer Kollision wird freier Platz seitlich genutzt, bevor das Label vertikal verschoben wird.

Läuft dasselbe identifizierte Gewässer am Quellknoten auf gegenüberliegenden
Seiten ein und aus, stehen seine Anschlüsse beidseitig im üblichen Winkel von 30°.
Es erhält dort eine gemeinsame Beschriftung mit der Kilometerangabe des
Quellereignisses. Maßgeblich sind der exakte gemeinsame Node und eine gemeinsame
OSM-Relation oder Gewässerkennung; gleiche Namen oder gerundete Kilometer reichen
nicht. Alle OSM-Anschlüsse bleiben erhalten. Bei einer unbenannten Quellfläche
steht deren Wassersymbol am Quellpunkt und ersetzt dort den zusätzlichen Quellkreis.

Seitenarme behalten ihre parallele Linie und erhalten diagonale Ein- und Ausleitungen. Die Beschriftung sitzt außen am oberen Anschluss. Innere Nebenläufe und deren Zuflüsse verwenden kürzere Anschlüsse. Zuflusslabels an Seitenarmen zeigen nur den Namen, ohne den Zusatz „am Seitenarm“. Brücken und benannte Punkte erhalten im Diagramm keinen Typpräfix; die Infobox nennt weiterhin die Objektart. Tunnelumrandungen folgen auch bei Teilabschnitten der tatsächlich gezeichneten Seitenarmlinie einschließlich der schrägen Anschlüsse. Bei kurzen Abschnitten werden die beiden diagonalen Endstücke auf die verfügbare Höhe begrenzt. Mehrere gleichseitige Anschlüsse am selben Knoten benötigen bei Bedarf längere Anschlusslinien, um ihre Labels zu trennen.

Die Layoutplanung reserviert die vollständigen gedrehten Textflächen und zusätzliche Abstände zwischen Ereignissen. Waagerechte Ereignislabels werden gegen diese Flächen geprüft und bei parallelen Seitenarmen nach außen versetzt. Die SVG-Breite umfasst auch lange äußere Labels. Die vorhandene proportionale Skalierung dient als Ausgangsverteilung; für die Beschriftung nötige Mindestabstände können diese Verteilung lokal strecken. Gewässerlängen und Kilometerwerte ändern sich dabei nicht.

Alle Strömungsrichtungen verwenden dasselbe innerhalb der Gewässerlinie beschnittene Chevron-Muster: waagerecht, senkrecht und diagonal.

## Ohne PBF-Build ausprobieren

Eine eigenständige Vorschau aus einem vorhandenen Gewässermodell:

```sh
flussdiagramme \
  --river-json-input dist-germany/rivers/Q130369020/river.json \
  --layout-preset metro \
  --waterway-link-mode none \
  --svg-output ellhofner-metro.svg
```

Für die vorhandene Website nur das SVG des Ellhofner Tobelbach ersetzen:

```sh
flussdiagramme \
  --river-json-input dist-germany/rivers/Q130369020/river.json \
  --layout-preset metro \
  --embedded \
  --svg-output dist-germany/rivers/Q130369020/Q130369020.svg
```

Zum Vergleich eignen sich außerdem Oker (`Q701512`), Röthenbach (`Q124261171`) und Eckergraben (`R15704005`). Ein vorhandenes River-Modell muss die Quell- und Mündungsstruktur bereits enthalten; ein Layoutwechsel ergänzt keine zuvor fehlenden OSM-Daten.

Bei einem neuen Regional-Build `--layout-preset metro` ergänzen. `--resume` prüft Änderungen der Renderoptionen derzeit nicht: Es übernimmt vorhandene SVGs auch dann, wenn eine andere Layoutvariante angefordert wird. Deshalb für eine vollständige Layoutumstellung ohne `--resume` bauen oder die vorhandenen Modelle gezielt erneut rendern.
