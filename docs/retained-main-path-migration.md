# Hauptpfadauswahl aus gehaltenem Graphzustand

`--graph-main-path` (Schema 74) verbindet den bestehenden nativen Graphaufbau
mit der nativen Komponenten-/Mündungs-/Pfadauswahl. Eine persistente Sitzung
kann `dataset_graph(..., save_as='graph', return_result=False)` aufrufen und danach
`graph_main_path('graph', save_as='main', return_result=False)`. Datensatz und
vollständiger Graph bleiben im Worker. Nur Handlebestätigungen werden übertragen;
das ausgewählte Pfadergebnis kann bei Bedarf einzeln abgefragt werden.

Der Graph wird im Worker derzeit als gehaltener JSON-Wert gespeichert. Es gibt
also weiterhin interne Serialisierung und Kopien; die Grenze ohne vollständigen
JSON-Rücktransport nach Python ist damit geschlossen, nicht die vollständige
native Modell-Orchestrierung. Der normale Modelltreiber verwendet weiterhin
seine bisherigen Adapter. Eine Umschaltung des produktiven Standards erfolgt
hier nicht.

## Reihenfolge und Kompatibilität

Gleiche Komponentenlängen und gleichwertige Routen verwenden die vorhandenen
Tie-Entscheidungen. Dafür bildet `id_order.rs` ausschließlich einfügende Mengen
von i64-IDs und ID-Paaren ab: 61-Bit-Integerhash, 64-Bit-Tupelhash, lineare Probes,
Perturbation, Vergrößerung und Wiedereinfügen in Tabellenreihenfolge. Die
Komponentenfilter folgen der kleinen/großen NetworkX-Subgraphansicht; die Kopie
des ausgewählten Graphen erhält ihre bisherige Nachbarschaftsreihenfolge.
Stringhashes, Löschungen und allgemeine Python-Objekte sind nicht Bestandteil
dieses begrenzten Kompatibilitätsmoduls.

Das explizite Profil heißt `cpython_64_networkx_filtered_v1`. Der Python-Aufrufer
akzeptiert dafür CPython 3.10–3.14 mit 64-Bit-Hash und NetworkX 3.0–3.7; andere
Laufzeiten werden bei diesem zusätzlichen Aufruf klar abgelehnt. Der Aufrufer
übergibt auch den bestehenden einfachen/kompensierten Summenmodus. Der bisherige
Einzelaufruf-Adapter bleibt verfügbar.

Primärquellen der Kompatibilitätsregeln:
- https://github.com/python/cpython/blob/v3.12.12/Objects/setobject.c
- https://github.com/python/cpython/blob/v3.11.14/Objects/tupleobject.c
- https://github.com/python/cpython/blob/v3.12.12/Objects/longobject.c
- https://github.com/networkx/networkx/blob/networkx-3.0/networkx/classes/coreviews.py

## Prüfstand

126 gezielte Fälle bestehen mit Debug-Worker: vorhandene Hauptpfad- und Worker-
Regressionen sowie 34 neue Fälle. Darunter liegen 240 zufällige Graphen mit
kollidierenden positiven/negativen IDs, Komponenten und gleich langen Wegen,
i64-Grenzen, Tabellenwachstum bis 79.000 Knoten und sechs echte Fixture-PBFs mit
wiederholter Graph-/Pfadkomposition ohne vollständigen Graphtransfer. Python-
Komponenten-, Subgraph- und Pfadadapter sind beim PBF-Nachweis blockiert.

Mit frischem Release-Worker und osmium bestehen alle **8.796 Tests**. Außerdem
bestehen 33 Rust-Tests, rustfmt, Clippy mit `-D warnings` und der installierte
Wheel-Smoketest aus einem isolierten Checkout des geprüften Quellstands.
Nachweis: migration-proofs/retained-main-path-reference-20261015.json.
Großdaten-/RSS-/Zeitabnahmen und die verbleibenden Modellphasen sind weiterhin offen.
