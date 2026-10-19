# Native Sitemaps und robots.txt (Schema 115)

Dieser Schritt nach #492 verschiebt die Sitemap-Serialisierung in einen nativen
Auftrag. Er umfasst XML-Escaping, Aufteilung nach URL-Zahl und UTF-8-Bytezahl,
Sitemapindex und robots.txt. Öffentliche Namen, Reihenfolge und Bytes bleiben
unverändert. HTML-Seiten, Unicode-casefold-Sortierung, URL-Normalisierung und
Ressourcenversionierung bleiben ausdrücklich Python-Arbeit.

## Auswahl und Grenze

Python bleibt Standard und Referenz. `prepare_web_site(..., sitemap_backend=...)`
und `build_seo_files(..., sitemap_backend=...)` unterstützen `python`, `rust` und
`compare`. Der Regional-Build leitet die Auswahl wie beim Objektindex vom
Modellbackend ab; sein Backend-Fingerprint nennt zusätzlich `sitemap` und bindet
das Worker-Binary. Bestehende CLI-Optionen bleiben gültig. Es gibt keinen stillen
Fallback bei einem nativen Fehler.

Python übergibt die bereits geordneten, fertigen URLs sowie die durch `urljoin`
bestimmten Discovery-URLs. Rust erhält weder HTML noch vorserialisiertes XML.
Python berechnet zur Eingabebindung unabhängig erwartete Dateinamen, Längen und
SHA-256-Werte inkrementell; es erzeugt dabei keine Referenzdateien. Diese Prüfung
wiederholt Escaping und Aufteilungsentscheidungen und ist verbleibende
Adapterarbeit, kein Nachweis für vollständig native SEO-Erzeugung.

## Protokoll und Veröffentlichung

`--sitemap` ist direkt und über eine bestehende Worker-Session verfügbar.
Schema 115 verlangt ein absolutes Outputroot und einen privaten, leeren
Staging-Ordner darunter, die URL-Liste, Part-URL-Präfix, Sitemap-URL und Limits.
Obergrenzen sind 50.000 URLs pro Sitemap, 52.428.800 Bytes pro XML-Datei,
50.000 Teile pro Index und 512 MiB für sämtliche erzeugten Dateien zusammen.
Die URL-Längengrenze von 2.048 Zeichen zählt Unicode-Codepoints statt UTF-8-Bytes.
Ein leeres urlset behält auch bei künstlich verkleinertem XML-Limit das bisherige
Referenzverhalten.

Rust schreibt jeweils einen XML-Teil in einen eigenen temporären Unterordner.
Erst nach vollständiger Berechnung erscheint `result`. Die Antwort enthält nur
Schema, URL-Zahl und geordnete Dateirecords mit Pfad, Bytezahl und SHA-256.
Python prüft die Antwort gegen die Eingaben, exakte Dateimenge, reguläre Dateien,
Symlink-Ausschluss, Länge und Inhalts-Hash. Danach übernimmt es Dateien per
`os.replace` und entfernt ausschließlich veraltete `sitemap-[0-9]{4,}.xml`.
Benutzerdateien wie `sitemap-custom.xml` bleiben erhalten.

Im Compare-Modus werden zusätzlich die unveränderten Python-Schreiber in einem
privaten Referenzordner ausgeführt; alle Bytes müssen übereinstimmen. Übernommen
werden anschließend die Referenzdateien. Fehler bei Berechnung, Protokoll oder
Validierung lassen bisherige Sitemaps und robots.txt erhalten. Die abschließende
Übernahme ist atomar pro Datei, keine Transaktion über die gesamte Site; zuvor
erzeugte HTML-Seiten gehören nicht zu dieser Fehlerisolationsgrenze.

## Prüfung

Die Abnahme und Messwerte werden nach Abschluss ergänzt. Der reproduzierbare
Sechslaufvergleich steht in `scripts/check-sitemaps.py`; er schaltet ausschließlich
diesen Schreiber um und vergleicht sämtliche öffentlichen Dateihashes mit der
vorherigen Niedersachsen-Abnahme. Ein nativer Aufruf fügt gegenüber dem bisherigen
Python-Schreiber einen RPC hinzu; geringerer Pipe-Verkehr wird hier nicht erwartet.
