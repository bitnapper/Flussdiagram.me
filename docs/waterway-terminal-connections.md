# Quell- und Mündungsgewässer bei zurückkehrenden Nebenläufen

Die enger begrenzte Korrektur widersprüchlicher Kanal-Way-Richtungen und ihre
Debug-Diagnosen sind separat in [Kanalausleitung mit Rückmündung](terminal-connections.md) beschrieben.

Ein separat identifiziertes Fließgewässer kann aus einem anderen Gewässer abzweigen und später wieder darin münden. Die Erkennung richtet sich nach Identität, gemeinsamen Endknoten und gerichteter Topologie, nicht nach `waterway=canal`, Namen, Länge oder Breite. Sie gilt auch für als `stream`, `river`, `drain` oder `ditch` gemappte Gewässer. Eine Wikidata-Kennung ist nicht erforderlich; eine eigene Wasserweg-Relation oder eine identifizierbare Way-Gruppe genügt.

Genau eine Elternrelation muss beide Enden über ihre gerichteten Hauptlauf-Ways verbinden und vor der Ausleitung sowie nach der Wiedereinleitung weiterlaufen. Die Ziel-Ways dürfen nicht gleichzeitig zum Hauptlauf der Elternrelation gehören. Zusätzliche Kontakte, mehrere Elternkandidaten, widersprüchliche Elternrichtungen und fehlende Fortsetzungen verhindern eine eindeutige Zuordnung und bleiben Debug-/QA-Diagnosen. Auch alternative Wege innerhalb der Elternrelation dürfen keine weiteren Kontakte zum Zielgewässer herstellen.

Im Diagramm des Nebenlaufs wird das Elterngewässer dann ausschließlich als Quell- und Mündungsgewässer dargestellt. Seine eigenen alternativen Wege, Nebenflüsse und Bauwerke werden nicht als paralleles Nebennetz des betrachteten Gewässers aufgenommen. Hauptpfad, Längenberechnung und die Positionen der Hauptlaufereignisse bleiben unverändert. Die vorhandene Korrektur widersprüchlich gemappter Canal-Way-Richtungen bleibt auf eindeutig nachgewiesene Canal-Ketten beschränkt; die Änderung dreht keine OSM-Ways im Datensatz um.

## Wasserflächen auf internen Nebenläufen

Die bestehende geometrische Wasserflächenprüfung wird zusätzlich auf nachgewiesene Seitenlauf-Routen angewandt. Durchflossene Seen, Teiche, Becken und Reservoirs erhalten einen beschrifteten Wasserflächen-Marker auf dem jeweiligen Seitenlauf. Der Marker fasst den durchflossenen Abschnitt zusammen; er stellt keine maßstäbliche Seeausdehnung dar. Polygon-Innenringe werden berücksichtigt. Bloße Nachbarschaft und punktförmige Randberührungen reichen nicht. Bereits im Hauptlauf dargestellte Wasserflächen werden nicht ein zweites Mal als Seitenlauf-Marker ausgegeben.

Der physische Abstand ab Ausleitung und das Trefferintervall stehen im Debug-Modell getrennt von der für das Layout interpolierten Hauptlaufposition. Der Marker trägt die OSM-Identität der Wasserfläche und wird für Metadaten und Karten-Highlighting exportiert. Es wird keine neue Gewässer-Route ausgewählt und die Seitenlauflänge fließt nicht in die Hauptlauflänge ein.

## Referenzfall und Grenzen

Der Testausschnitt `tests/fixtures/muehlengraben_terminal_and_lake.json` stammt aus der OSM-API vom 8. Oktober 2026: [Mühlengraben, Relation 3626533](https://www.openstreetmap.org/relation/3626533), [Sieber, Relation 2393538](https://www.openstreetmap.org/relation/2393538), [Juessee, Relation 72168](https://www.openstreetmap.org/relation/72168). © OpenStreetMap-Mitwirkende, ODbL. Der räumlich begrenzte Ausschnitt enthält die für diese Verbindung nötige lokale Umgebung, nicht die vollständige Sieber.

Tests vergleichen den Hauptpfad, die Länge und Hauptlaufereignisse mit der vorherigen Klassifikation und prüfen kompakte, Metro- und breite SVGs sowie JSON-Roundtrip, Metadaten und GeoJSON-Identitäten. Der Mühlengraben bekommt die Sieber an beiden Enden und den Juessee auf seinem internen Nebenlauf. Die Umkehransicht wird mit kleinen gerichteten Netzen getestet. Die bestehende Größenbegrenzung der allgemeinen Seitennetz-Suche bleibt bestehen; diese Änderung hebt sie nicht für große Nebennetze auf.

Für Seitenläufe werden die Begrenzungsrechtecke der Wasserflächen einmal pro Gewässermodell vorbereitet, erst wenn eine geeignete Seitenroute geprüft wird. Nur räumlich überlappende Kandidaten durchlaufen die unveränderte genaue Polygonprüfung. Auch Flächen, die eine Route vollständig umschließen, werden berücksichtigt. Die Member-Ways einer Wasserflächenrelation bleiben unabhängig vom Kandidatenfilter ausgeschlossen, damit daraus keine zusätzlichen eigenständigen Seen entstehen. Ohne verwertbare Begrenzung wird ein Objekt konservativ weiter geprüft. Der Hauptlauf nutzt unverändert die bisherige Prüfung.

Der erste Deutschland-Vergleich zeigte eine Laufzeitregression durch wiederholte vollständige Wasserflächenprüfungen (1:00:46 auf 1:08:48). Diese historischen Zahlen sind kein Nachweis für die Laufzeit des aktuellen Stands; bei Änderungen an diesem Pfad ist der Vergleich mit denselben PBF-Eingaben zu wiederholen. Die Tests vergleichen vollständige Passage-Ergebnisse einschließlich Innenringen, Segmentkreuzungen, Randberührungen und unvollständigen Geometrien sowie das komplette Mühlengraben-Modell mit der ungefilterten Prüfung. Eine lokale synthetische Messung mit 1.500 entfernten zusätzlichen Teichen und zwölf Routen benötigt einschließlich Vorbereitung 0,028 statt 3,07 Sekunden (Median von drei Wiederholungen); daraus lässt sich keine Deutschland-Gesamtlaufzeit ableiten.
