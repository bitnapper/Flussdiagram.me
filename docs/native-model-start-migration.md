# Erste native Modellkomposition aus gehaltenem PBF-Datensatz

`dataset_model_start(dataset_key, river_id, save_as=...)` verbindet erstmals
mehrere fachliche Modellphasen innerhalb des Rust-Workers. Der Python-Aufrufer
übergibt Datensatzhandle, Identität und deklarative Feature-/Runtimekonfiguration.
Rust übernimmt Graphaufbau, Hauptkomponente/Mündung/Pfad, Terminal-Elternbeweis,
Vorrang stehender Gewässer, Stammorientierung und laufende Entfernungen,
Punktereignisse sowie stehende Quell-/Mündungsgewässer.

Der Aufruf gibt ausschließlich Handle und Haltegröße zurück. Der Zustand enthält
Graph und Zwischenergebnisse; `get(key, pointer='/positions')` fragt bei Bedarf
gezielt einen Bestandteil ab. RFC-6901-Escapes, fehlende Ziele und Fehlererholung
sind geprüft. Modellfehler und nicht erfolgreiche Übernahmen erhalten vorherige
Zustände. Ein Datensatz lässt sich im selben Prozess wiederholt verwenden.

Dieser Aufruf liefert einen **Modellanfang**, noch kein vollständiges RiverModel.
Insbesondere Passagen, Projektion/Kreuzungen, Seitenläufe/Transfers, vollständige
Quell-/Mündungsverbindungen und abschließende Modellmetadaten stehen aus. Der
normale Python-Modelltreiber verwendet weiterhin seine bisherigen Adapter.

## Ressourcen

Der gehaltene Zustand verwendet intern JSON-Werte. Native Datensätze bleiben
native Strukturen, doch die Fachgrenzen werden in dieser Kompositionsstufe noch
intern serialisiert. Der Worker zählt serialisierte Bytes über einen Schreib-
zähler, ohne dafür eine große zusätzliche Ausgabedatei oder Bytekopie aufzubauen.
Bei `return_result=false` verschiebt er Ergebnisse direkt in den Haltespeicher.
Dies ist weiterhin keine harte RSS-Grenze und keine Leistungszusage. Die bisher
beschriebenen Budget-, Frame-, Timeout- und Prozessgruppengrenzen gelten.

## Nachweis

30 neue Fälle prüfen sechs Fixture-PBFs, wiederholte Modellstarts, Kilometer und
Punktlabels, korrekte Terminalorientierung, Überlappungen und Richtungsdiagnosen,
stehende Gewässer trotz unvollständiger/mehrdeutiger Elternbeweise sowie gleiche
Elternrouten mit kollidierenden großen Way-IDs. Die bisherigen Python-Algorithmen
und Paketadapter sind beim nativen Aufruf blockiert. Fehler bei Schema, Profil,
Regeln, Datensatz oder Handles erhalten vorigen Zustand; Pointer-Escapes und
Nullwerte sind zusätzlich geprüft.

Alle **8.826 Tests** bestehen mit frischem Release-Worker und osmium. Ebenfalls
bestehen 192 gezielte Modellstart-/Hauptpfad-/Worker-/Stammfälle, 33 Rust-Tests,
rustfmt, Clippy und ein separat installierter Wheel-Smoketest aus einem isolierten
Checkout. Nachweis: migration-proofs/native-model-start-reference-20261015.json.
Der vorherige Hauptpfad-Schritt ist mit 8.796 Gesamttests, 33 Rust-Tests, Clippy,
Release-Build und installiertem Wheel nachgewiesen; siehe
retained-main-path-migration.md.
