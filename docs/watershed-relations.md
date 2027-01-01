# Flusssysteme in OpenStreetMap

**Entwurf zur Diskussion, Januar 2027.** Die Umsetzung ist zurückgestellt.
Das [OSM-Wiki](https://wiki.openstreetmap.org/wiki/Relation:watershed) beschreibt
mehrere Nutzungsweisen von `type=watershed`. Es gibt dafür bislang kein
abgestimmtes Schema. Hier geht es um das Gewässernetz. Die Grenzen der
Einzugsgebiete bleiben Gegenstand des [Flächenimports](catchments.md).

## Vorschlag für eine einheitliche Zuordnung

Jedes Flusssystem beschreibt seinen eigenen Hauptlauf und die unmittelbar
einmündenden Gewässer. Die Mitgliedschaft weiter oberhalb ergibt sich rekursiv.
So muss eine Änderung an einem Bach nur an einer Stelle gepflegt werden.

| Rolle | Bevorzugtes Mitglied | Bedeutung im Entwurf |
| --- | --- | --- |
| `main_stream` | `type=waterway` | Hauptgewässer des Systems, einschließlich seiner dort gepflegten Arme |
| `tributary` | `type=waterway` | Direkt einmündender Zufluss ohne eigene Systemrelation |
| `subbasin` | `type=watershed` | Direkt einmündendes Teilsystem mitsamt seinem Hauptgewässer |
| `side_stream` | Way | Nebenarm, falls der Hauptlauf mit einzelnen Wegen erfasst ist |

Wo eine Gewässerrelation fehlt, bleiben einzelne Wege mit der entsprechenden
Rolle möglich. Es gibt keine Pflicht, für jeden Bach eine Relation anzulegen.
Existiert ein Teilsystem, genügt dessen Verweis. Sein Hauptgewässer wird im
Elternsystem nicht nochmals als Zufluss eingetragen. Die Elternschaft ergibt
sich aus den Mitgliedschaften. Vorhandenes `parent_basin` kann als beschreibender
Hinweis dienen, ein Name allein identifiziert das Elternsystem nicht eindeutig.

Beispiel für die vorgeschlagene Struktur (kein Abbild des Ist-Zustands):

    Argen (watershed)
    ├── main_stream → Argen (waterway)
    ├── subbasin → Obere Argen (watershed)
    │   ├── main_stream → Obere Argen (waterway)
    │   └── tributary → direkter Zufluss (waterway oder Ways)
    └── subbasin → Untere Argen (watershed)
        └── main_stream → Untere Argen (waterway)

Bei Verzweigungen und Überleitungen müssen mehrere Abflusswege möglich
bleiben. Eine bloße Kreuzung oder ein Kanalanschluss belegt keine Zugehörigkeit.
Vor einer Umstellung sind Rollen, Kompatibilität mit Auswertern und die
Behandlung solcher Sonderfälle mit der OSM-Community abzustimmen.

## Ausgangsdaten und Pilotprüfung

Die lokalen PBF-Auszüge zum Zeitpunkt der Untersuchung enthielten 33
Watershed-Relationen in DACH und 744 in Europa. Die Ausschnitte überlappen.
In der [Argen](https://www.openstreetmap.org/relation/20041016) waren alle
3.220 Wege der [Oberen Argen](https://www.openstreetmap.org/relation/20040969)
und 5.154 von 5.164 Wegen der [Unteren Argen](https://www.openstreetmap.org/relation/20041077)
direkt enthalten. Die zehn Abweichungen sind Prüfkandidaten. In der
[Düssel](https://www.openstreetmap.org/relation/1697757) kam
[Weg 23398972](https://www.openstreetmap.org/way/23398972) als Hauptlauf
und zusätzlich ohne Rolle vor.

1. `type=watershed` separat importieren, auch bei zusätzlichem `waterway=river`.
   Direkte Mitglieder, Rollen und Hierarchie erhalten. Flache, verschachtelte
   und gemischte Relationen sowie leere Rollen unterstützen.
2. Wege rekursiv auflösen, Mehrfachpfade zusammenführen und Zyklen erkennen.
   Mit der tatsächlichen Fließrichtung und den Zuflüssen vergleichen.
   Fehlende Daten am Ausschnittrand als ungeklärt behandeln.
3. An Argen, [Schussen](https://www.openstreetmap.org/relation/20050712) und
   [Bregenzer Ach](https://www.openstreetmap.org/relation/20040881) testen.
   Fehlende oder fremde Mitglieder, Rollenwidersprüche und Lücken je Relation
   zusammenfassen. Kein Fehler allein wegen fehlender Systemrelation oder
   abweichender Modellierung.
4. Abweichungen in Karte und Admin-QA sichtbar machen, mit gezieltem
   JOSM-Aufruf zur Prüfung. Später Änderungsvorschläge als Datei anbieten.
   Keine automatischen Änderungen an OSM.
