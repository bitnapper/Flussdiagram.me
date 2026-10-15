# Native Passage-Container und Barrierefreiheitstitel

Protokoll 71 ergänzt `passage_containers`: je endgültiger Platzierung ein Paar aus Modellindex und drei Fragmenten (öffnende Gruppe, Titel, schließende Gruppe). Die Zuordnung verwendet dieselbe Platzierungsreihenfolge wie Flächen, Interaktionen und sichtbare Beschriftungen. Gleiche OSM-IDs und mehrfach referenzierte Modellobjekte bleiben getrennte Platzierungen.

Rust erzeugt ID, Typ- und Tiefenklassen, endgültige Renderseite, OSM-Datenattribut, `role="group"`, `aria-label`, `tabindex="0"` und `title`. Metro erzeugt die Container nach der endgültigen Labelseitenwahl neu. Der zugängliche Name bleibt unabhängig von der sichtbaren Beschriftungsposition: deutscher Typname plus vorhandener Name, sonst nur Typname. Unbekannte Typen behalten ihren Typtext. HTML-Escaping, Unicode, Leerzeichen und Zeilenumbrüche entsprechen dem Python-Renderer.

Der Adapter prüft Anzahl und Modellindizes, Fragmenttypen und -grenzen, XML-Struktur, sämtliche Attribute, endgültige Seite und Tiefe, zugänglichen Namen und Titel. Deklarationen, zusätzliche Elemente, Attribute und falsche Abschlüsse werden verworfen. Compare vergleicht zusätzlich die exakten Fragmente gegen die Python-Referenz. Fehler überschreiben keine vorhandene SVG-Datei.

Die native Ausgabe verwendet keine Python-Helfer für Passage-Container, Titel, Flächen, Interaktionen oder Beschriftungen. Python montiert die geordneten Fragmente weiter mit unveränderten Zeilenumbrüchen und erzeugt Debugkarten. Andere Ebenen, Styles und Gesamtdokument bleiben im bisherigen Renderer; Python bleibt Standard.

Die Tests decken Typersatz, Namen mit XML-Zeichen und Unicode, leere Namen, verschachtelte und umgekehrte Abschnitte, große IDs, doppelte IDs und gemeinsame Objekte, alle drei Layouts sowie fehlerhafte Worker-Antworten ab. Der JSON-Nachweis unter `docs/migration-proofs/passage-container-svg-reference-20261015.json` dokumentiert die abschließenden Tests und SVG-Vergleiche.
