# Native Ereignisbeschriftungen und Interaktionen am Hauptlauf

Protokoll 72 ergänzt `event_annotations`: Modellindex und geordnete SVG-Fragmente für jedes sichtbare Ereignis am Hauptlauf. Rust erzeugt die optionale Führungslinie, die unsichtbare Trefferfläche und den optionalen Beschriftungstext einschließlich Debug-Auslöser. Die Ereignissymbole waren bereits nativ. Python montiert weiterhin die Ereignisgruppen und Debugkarten.

Die Serialisierung verwendet die endgültige Labelseite, den Abstand und die Baseline des Renderplans. Metro erzeugt die Fragmente nach der abschließenden Kollisionsplanung erneut. Bereits geplante mehrzeilige Texte bleiben unverändert; andernfalls gelten dieselbe Breitenabschätzung, Zeichenanzahl und Umbruchstelle am Gedankenstrich wie in Python. Der Kilometertext steht jeweils innen. Identität und gemeinsam verwendete Kilometerangaben bleiben erhalten, auch bei gleichen IDs oder mehrfach referenzierten Objekten. Mündungen erhalten weiterhin keine Führungslinie. Kleine vertikale Abstände unter einer halben Einheit unterdrücken die Führungslinie; Trefferflächen bleiben vorhanden.

Die bisherige Zahlendarstellung bleibt erhalten: Text-x verwendet die ursprüngliche Ganzzahl-/Gleitkommadarstellung, Pfade und Baselines zwei Nachkommastellen und Kilometertexte eine Nachkommastelle. Namen, Unicode, HTML-Escaping und lokale Debugverweise werden nativ serialisiert.

Der Adapter prüft Platzierungsreihenfolge und Modellindex, erlaubte Elemente und Attribute, Pfadgrammatik, endliche Koordinaten, IDs/Klassen, Ausrichtung, Zeilenstrukturen, sichtbaren Text und genaue lokale Debuglinks. Compare vergleicht zusätzlich sämtliche Fragmentbytes mit der Python-Referenz. Fehler erhalten bestehende Ausgabedateien. Native Komplettausgaben funktionieren mit gesperrten Python-Helfern für Ereignisbeschriftung, Führungslinien, Trefferflächen, Textreihenfolge, Umbrüche und Debug-Auslöser.

Die zusätzlichen Tests decken alle Ereignistypen, Namen mit XML-Zeichen und Unicode, leere Texte, lange Namen, gleiche Kilometer, gemeinsame Objekte, Quellfortsetzungen, Mündungen, Rundungsgrenzen und fehlerhafte Worker-Antworten ab. Abschließende Prüfzahlen und SHA-256-Vergleiche enthält `docs/migration-proofs/event-annotation-svg-reference-20261015.json`.

Ereigniscontainer, Debugkarten, übrige Texte und Interaktionen, Links, Styles und die Dokumentmontage bleiben Python. Python bleibt Standard. Diese Stufe enthält keine neue Leistungszusage oder atomare Gesamt-SVG-Veröffentlichung.
