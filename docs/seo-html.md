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

Die vollständige lokale Python-Suite besteht **11.988 Tests in 375,79 Sekunden**
in einem grünen Lauf ohne Skips. Hinzu kommen **78 Rust-Tests**, Clippy für alle
Targets mit `-D warnings`, Formatprüfung und der Wheel-Installationstest. Vorher
bestanden 237 gezielte Python-Fälle, darunter 83 neue HTML-Fälle. Diese prüfen
Rust/Compare und direkte/Session-Aufrufe, vollständige öffentliche Ausgabe,
Unicode- und JSON-LD-Escaping, Zahlen-/Namenskonvertierung, doppelte Kennungen,
Template-Newlines, Protokollfehler, Symlinks, Quoten und Validierungsfehler vor der
Veröffentlichung. Der [Suite-Nachweis](migration-proofs/full-suite-schema116-20261019.json)
gilt lokal und ist keine CI-Behauptung.

`scripts/check-seo-html.py` schaltet ausschließlich den HTML-Schreiber um;
Sortierung, Modell-/Objektindex-, Kachel- und Sitemap-Backends bleiben identisch.

Reproduktion des realen Vergleichs:

```sh
PYTHONPATH=src python scripts/check-seo-html.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command /path/to/flussdiagramme-catalogue-geometry
```

Alle sechs frischen Builds bestehen mit jeweils **608 bytegleichen öffentlichen
Dateien**, gleichen Build-Berichten nach Entfernen ausschließlich von
`slowest_phase` und gleichen Cache-Inhalten nach Normalisierung ausschließlich
der Modell-mtime. Es gab keine wiederverwendeten Gewässer, Batchfehler,
Guard-Auslösungen oder Staging-Reste; alle Worker wurden beendet und gehaltene
Quellen freigegeben. Der [vollständige Bericht](migration-proofs/niedersachsen-seo-html-20261019.json)
enthält Quell-, Binary- und PBF-Hashes, die Gewässerauswahl und Einzelmessungen.

| Median | Python-HTML | Natives HTML |
| --- | ---: | ---: |
| HTML-Phase | 6.649 ms | 11.201 ms |
| HTML-RPCs | 0 | 1 |
| Anfrage + Antwort | 0 Bytes | 17611 Bytes |
| Instrumentierter Gesamtlauf | 88.862 s | 85.245 s |
| Abgetastete Prozessbaum-RSS-Spitze | 4070887424 Bytes | 4075380736 Bytes |

Die native HTML-Phase kostet hier rund 4.55 ms zusätzlich.
Das ist ein Schritt zur vollständigen nativen Verarbeitung, kein Nachweis einer
Gesamtbeschleunigung oder Speicherverbesserung. Die HTML-Messung enthält
Skalaraufbereitung, Template-Hashing, Worker, Dateiprüfung, Übernahme und Cleanup;
sie schließt das vorher gemeinsame Lesen/Sortieren des Manifests und die
Basis-URL-Normalisierung aus. Der Gesamtlauf schließt Python-Start/Imports aus.
RSS wird nominal alle 50 ms abgetastet und kann geteilte Seiten mehrfach zählen.
Es wurden weder physisches I/O noch ein erzwungen kalter Dateisystemcache gemessen.
Die Abnahme gilt für diese eine Region/Auswahl; Grenz- und Fehlerfälle sind
zusätzlich gezielt geprüft. Webressourcen-Kopieren/Versionieren und die
verbliebene Python-Vorbereitung/Orchestrierung sind weitere Migrationsarbeit.
