# Native SEO-HTML-Erzeugung (Schema 116)

Dieser Folgeschritt auf #493 erzeugt Gewässerseiten, Gewässerverzeichnis und
JSON-LD in einem nativen Auftrag. Er liest außerdem die drei bereits kopierten
Hauptseiten (`index.html`, `impressum.html`, `datenschutz.html`) aus geprüften
Dateien und ersetzt darin wie bisher die Produktionsbasis durch die gewählte
Site-URL. Öffentliche Dateinamen, Links, HTML-Bytes und Reihenfolge bleiben gleich.

Python bleibt Standard und Referenz. `build_seo_files` und `prepare_web_site`
nehmen zusätzlich `html_backend="python"|"rust"|"compare"` an; der Regional-Build
leitet diese Auswahl vom bestehenden Modellbackend ab und führt `seo_html` im
Backend-Fingerprint. Das Worker-Binary muss dafür neu gebaut werden. Sitemaps und
robots.txt bleiben ein eigener Schema-115-Auftrag.

## Verbleibende Vorbereitung

Python liest und prüft das Manifest, normalisiert die Basis-URL, sortiert mit
seiner bisherigen Unicode-`casefold`-Semantik und stabilen Gleichständen und
validiert Q-/R-/W-Kennungen. Der Adapter erhält die bisherigen `str`-Umwandlungen,
Wahrheitswerte, `urljoin`-/`quote`-Ergebnisse und `.2f`-Zahlenformatierung. Diese
Skalare gehen an Rust; kein vorserialisiertes HTML und kein JSON-LD werden durch
die Pipe geschickt. Beschreibungstexte, HTML-Escaping, Metadatenblöcke,
JSON-LD-Feldreihenfolge/Leerzeichen und sämtliche HTML-Vorlagen entstehen nativ.

Doppelte Kennungen bleiben mehrfach im Verzeichnis und in der URL-Liste, während
die letzte Seite in der bestehenden sortierten Reihenfolge die Datei bestimmt.
Ein See kann weiterhin einen Längenblock erhalten, falls das Manifest einen
numerischen Wert enthält; seine Beschreibung bleibt die bisherige See-Beschreibung.

## Dateigrenze und Fehlerverhalten

Schema 116 wird direkt und über eine Worker-Session angeboten. Drei benannte
Template-Dateien werden über absoluten Pfad unter dem Outputroot, Größe,
Nanosekunden-mtime und SHA-256 gebunden. Rust prüft diese Daten vor/nach dem
begrenzten Lesen und normalisiert CRLF/CR wie `Path.read_text`. Symlink-Templates
und ein Symlink für das veröffentlichte `rivers`-Verzeichnis werden im nativen
Pfad ausdrücklich abgelehnt. Jedes Template hat höchstens 16 MiB; höchstens eine
Million Records und insgesamt 512 MiB erzeugte HTML-Dateien sind erlaubt.

Rust schreibt eine vollständige Generation in einen eigenen temporären Ordner.
Erst danach erscheint das private `result`. Die Antwort enthält Records-/Seitenzahl
und die exakte sortierte Liste aus Pfad, Bytezahl und SHA-256. Python prüft Schema,
Zählwerte, erlaubte Pfade, Dateimenge, Verzeichnisse, Symlink-Ausschluss, Gesamtlimit,
Längen und Dateihashes. Die normale Rust-Prüfung verifiziert diesen Dateivertrag;
sie rendert nicht nochmals alle HTML-Bytes in Python. Der explizite Compare-Modus
prüft zusätzlich sämtliche Bytes gegen die Python-Referenz und übernimmt deren
Dateien. So werden auch semantische Abweichungen mit neu berechnetem Hash erkannt.

Berechnungs-, Protokoll- und Validierungsfehler lassen bestehende HTML-Dateien
und veraltete Seiten erhalten. Nach erfolgreicher Prüfung übernimmt Python die
Dateien mit `os.replace` und entfernt nur obsolete generierte Q-/R-/W-HTML-Dateien.
Benutzerdateien und gleichnamige Verzeichnisse bleiben erhalten. Die abschließende
Übernahme ist atomar pro Datei, keine Transaktion über den gesamten Webordner.
Ein nachfolgender Sitemapfehler rollt zuvor übernommenes HTML nicht zurück.

## Abnahme

Tests und sechs reale Vergleichsbuilds werden nach ihrem Abschluss hier ergänzt.
`scripts/check-seo-html.py` schaltet ausschließlich den HTML-Schreiber um;
Sortierung, Modell-/Objektindex-, Kachel- und Sitemap-Backends bleiben identisch.
