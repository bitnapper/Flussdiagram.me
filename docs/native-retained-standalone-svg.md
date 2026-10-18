# Gehaltenes Modell auch für regionale Standalone-SVGs

Bei `--standalone-svg` verwendet der native Regionalbatch jetzt denselben
gehaltenen Modellschlüssel für die primäre Website-SVG und die zusätzliche
Standalone-SVG. Beide Exporte nutzen Schema 96. Der bisherige erneute Versand
des vollständigen Modells mit Schema 95 entfällt auch für die Zusatzdatei.
Schema 96 aus der vorigen Stufe genügt; es gibt kein neues Rust-Protokoll.

Der vorhandene Batch-Besitzer gibt den Modellschlüssel weiterhin erst nach dem
vollständigen Rücklauf der Flussverarbeitung frei. Die Standalone-Datei entsteht
somit innerhalb derselben Lebensdauer wie die primäre Datei. Fehler werden wie
bisher als Fehler dieses Flusses gemeldet; andere Flüsse können weiterlaufen,
alle batch-eigenen Modelle werden freigegeben und fremde Handles bleiben erhalten.
Cachetreffer exportieren keine SVG erneut.

Datei-/Planprüfung, Compare und atomare Veröffentlichung jeder einzelnen Datei
werden wiederverwendet. Das ist keine gemeinsame Transaktion beider SVGs.
Python-Rendering und freie native SVG-Aufrufe ohne gehaltenen Modellschlüssel
bleiben verfügbar. Layout, Stylesheet, Optionen, Kilometerabfragen, Objekt-Token
und vollständige Planantworten werden weiterhin übertragen.

Die Tests vergleichen beide Varianten bytegenau mit dem bisherigen gemischten
Pfad für alle drei Layouts, beide Skalierungen und ein/zwei Modellworker. Sie
sperren freie SVG-Aufrufe, prüfen denselben Schlüssel für beide Varianten und
einmaligen Drop danach sowie Cleanup bei Standalone-Fehlern und Cachetreffern.
