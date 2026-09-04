<!--
Referenzmaterial aus einer früheren Projektnotiz des Nutzers.
Die folgenden Inhalte wurden bewusst in ihrer ursprünglichen Form übernommen.
Sie dokumentieren mögliche Sonderfälle und sind kein pauschaler Implementierungsauftrag.
-->

# Waterway Browser

## Abfragen in Overpass-QL

### Schneidende Objekte

```
[out:json][timeout:25];
/*
 * Relation inkl. enthaltener Objekte abrufen.
relation(2404874);
(._;>;);

/*
 * Schneidene Objekte (Radius 0)
 * /
way(around:0);
(._;>;);

/*
 * Schneidende Objekte auf Position auf der 'Linie' reduzieren?
 * Schwierig. Kein Ansatz.
 * 
 * Reduzieren auf type(nwr), id, name, alt_name,
 * typ(straße, wasserweg, ...), layer ...
 */

out;
```

### Wasserwege in einer Bounding-Box als Liste inkl. Metadaten anzeigen

## Länge eines Wasserweges ausgeben

Problem: Parallele Strecken werden addidert.

```
[out:json][timeout:25];
relation(2388485);
(._;>;);
make stat number=count(ways),length=sum(length());
(._;>;);
out;
```

## Beginn eines Waserweges

### Quelle

```
* Freibierquelle
|
| Sperrlutter
|
```

### Zusammenfluss zweier Gewässer

```
Werra | | Fulda
      \ /
       |
       | Weser
       |
```

Implementierter Spezialfall am oberen Ende des Hauptflusses: Enden dort mindestens zwei eigenständige, benannte und gerichtet zufließende Gewässer, werden sie als gleichrangige Quellflüsse und der gemeinsame Node als `Entstehung` dargestellt. Wasserweg-Relationen bilden die bevorzugte Identität über mehrere Ways hinweg. Eine Wasserfläche hat Vorrang; ein Kandidat mit Name oder Wikidata-ID des Hauptflusses verhindert die Erkennung, weil dann eine unvollständige Hauptlauf-Fortsetzung wahrscheinlicher ist. Referenz: Oker aus Großer und Kleiner Oker am Node `2331912573`.

### Ausleitung aus Fließgewässer

```
| Sperrlutter
|
|\
| \ Hüttengraben
|  \
|   \
```

### Ausleitung aus Standgewässer

```
   ___
 /     \
|       | Teich/See
 \_____/
    |
    | Fluss
    |
```

### Quellgebiet

- Moor
- Mehrere Quellbäche, ggf. mit mehreren Quellen.  vgl. Delta?

## Verlauf

- Durchfließendes Gewässer (Teich oder See): umgesetzt für geschlossene Wasser-Ways und Wasser-Multipolygone mit mindestens zwei gemeinsamen Nodes des Hauptpfads. Ein- und Austritt bilden einen Abschnitt hinter dem Hauptlauf; vollständig enthaltene Abschnitte werden schmaler verschachtelt. Flussbetten (`water=river`, `waterway=riverbank`) sind ausgeschlossen. Ohne gemeinsamen OSM-Node ist später geometrische Projektion nötig.
- Linienförmiges Wehr oder Damm: umgesetzt für `waterway=weir|dam` und `barrier=weir|dam`. Gemeinsame Hauptpfad-Nodes reduzieren den Way auf ein einzelnes Ereignis. Standardposition ist die Mitte des Trefferintervalls. Teilt ein Damm einen Treffernode mit dem unteren Rand eines durchflossenen Gewässers, wird er stattdessen exakt auf diese Abschnittsgrenze gesetzt. Referenzen: Vorstaumauer der Oker, Way `26199693`, sowie Okertalsperre, Way `24866840`, am unteren Rand des Okerstausees, Way `4933680`.
- Stromschnellen: `waterway=rapids` wird bei mindestens zwei gemeinsamen Hauptpfad-Nodes als durchflossener Abschnitt statt als hydrologischer Ast dargestellt.
- Furt
  - gemeinsamer POI von Wasserweg und kreuzendem Weg
  - kreuzende Linie des Wasserweges ohne gemeinamen Punkt
- Brücke, kreuzende Linie des Wasserweges ohne gemeinamen Punkt
- Aqueduct
  - Teil des Verlaufs (linie) über einem anderen Objekt
  - kreuzender Weg ohne gemeinsamen Punkt über dem Wasserweg
  - im Wasserweg mündendes Aqueduct
- culvert / tunnel
  - way: Abschnitt des Wasserweges
  - way: intersecting other waterway or street

### Gabelung

Gabelung mit gleichwertigen Armen (both: main_stream)

```
main_stream  |
            / \
main_stream | | main_stream
            \ /
main_stream  |
```

Gabelung mit ungleichwertigen Armen (main_stream, side_stram)

```
main_stream | 
            | \
main_stream | | side_stream
            | /
main_stream |
```

Komplexere Gabelungen?

```
   |       |
   |\      |\
  /| |     | |\
 | |/      | |/
  \|       | /
   |       |/
```

## Mündung

### Stehendes Gewässer

```
    |
   _|_
 /     \
|       | Teich/See/Meer
```

### Fließgewässer

```
            |   /
            |  /
Sperrlutter | / Hüttengraben
            |/
            |
```

### Delta

OMG.

```
     |
    / \
   /|  \
  / |   \
 /  |\   \
/  /| | /|\
| / | \/ | \
```

# Probleme im Mapping

Welche Probleme falscher Daten könnten auftreten. Ggf. können auch Fehler keine formalen Fehler sein.
