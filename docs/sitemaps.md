# Native Sitemaps und robots.txt (Schema 115)

Dieser Schritt nach #492 verschiebt die Sitemap-Serialisierung in einen nativen
Auftrag. Er umfasst XML-Escaping, Aufteilung nach URL-Zahl und UTF-8-Bytezahl,
Sitemapindex und robots.txt. Die Migration hat die öffentlichen Namen,
Reihenfolge und Dateiinhalte beibehalten. HTML-Seiten, Unicode-casefold-Sortierung, URL-Normalisierung und
Ressourcenversionierung bleiben ausdrücklich Python-Arbeit.

## Trainingspräferenz

Die Website-Erzeugung schreibt `robots.txt` in das öffentliche
Ausgabeverzeichnis. Die Gruppe `User-Agent: __usage_ai-training` mit
`Disallow: /` signalisiert für alle Pfade eine Präferenz gegen die Nutzung
zum Training generativer KI. Eine eigene Crawl-Gruppe bittet GPTBot und
ClaudeBot, keine Pfade abzurufen. Die allgemeine Crawler-Gruppe erlaubt
den Zugriff und verweist auf die Sitemap.
[Internet-Draft, Abschnitt 4](https://datatracker.ietf.org/doc/html/draft-kelley-aipref-training-preference-signal-00#section-4)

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

Die vollständige lokale Python-Suite besteht **11.905 Tests in 364,57 Sekunden**
in einem grünen Lauf, ohne Skips. Dazu kommen **76 Rust-Tests**, Formatprüfung,
Clippy über alle Targets mit `-D warnings` und der Wheel-Installationstest.
Die neue Schnittstelle umfasst 60 Python-Testfälle: direkte und Session-Aufrufe,
Rust/Compare, vollständige SEO-Parität, Unicode-/XML-Grenzen, Aufteilung,
veraltete Teile, manipulierte Antworten/Dateien und Fehlerisolierung.
Der genaue [Suite-Nachweis](migration-proofs/full-suite-schema115-20261019.json)
ist ein lokales Ergebnis, kein CI-Ergebnis.

Der reproduzierbare Sechslaufvergleich steht in `scripts/check-sitemaps.py`:

```sh
PYTHONPATH=src python scripts/check-sitemaps.py \
  --pbf-input /tmp/niedersachsen-261015.osm.pbf \
  --osmium-command /tmp/osmium-runtime/usr/bin/osmium \
  --rust-command /path/to/flussdiagramme-catalogue-geometry
```

Er schaltet ausschließlich diesen Schreiber um. Drei frische Builds pro Modus
laufen paarweise in wechselnder Reihenfolge, mit demselben Code, Binary, PBF,
Ressourcen und acht Gewässerkennungen. Alle öffentlichen Dateihashes werden mit
der vorherigen Niedersachsen-Abnahme verglichen. Ein nativer Aufruf fügt
einen RPC gegenüber dem Python-Schreiber hinzu; geringerer Pipe-Verkehr wird
hier nicht erwartet.

Alle sechs Builds bestehen: jeweils **608 bytegleiche öffentliche Dateien**,
identische Build-Berichte nach Entfernen ausschließlich von `slowest_phase`
und identische Cache-Inhalte nach Normalisierung ausschließlich der Modell-mtime.
Keine wiederverwendeten Gewässer, Batchfehler, Guard-Auslösungen oder
Staging-Reste; sämtliche Worker wurden beendet und gehaltene Quellen freigegeben.
Der [vollständige Bericht](migration-proofs/niedersachsen-sitemaps-20261019.json)
enthält Eingabe-/Binary-/Quellhashes und alle Einzelmessungen.

| Median | Python-Schreiber | Nativer Schreiber |
| --- | ---: | ---: |
| Sitemap-/robots-Phase | 0.381 ms | 2.290 ms |
| Sitemap-RPCs | 0 | 1 |
| Anfrage + Antwort | 0 Bytes | 2883 Bytes |
| Instrumentierter Gesamtlauf | 88.602 s | 93.342 s |
| Abgetastete Prozessbaum-RSS-Spitze | 4067266560 Bytes | 4133691392 Bytes |

Die native Phase kostet hier rund 1.91 ms zusätzlich.
Dieser Schritt schließt eine Sprachgrenze; er weist keine Gesamtbeschleunigung
oder Speicherverbesserung nach. Gesamtlaufwerte enthalten natürliche Streuung,
Python-Start/Imports sind ausgeschlossen. Die RSS-Abtastung erfolgt nominal alle
50 ms und kann gemeinsam genutzte Seiten mehrfach zählen. Es gibt weder eine
physische I/O-Messung noch einen erzwungen kalten Dateisystemcache. Die kleine
Gewässerauswahl erreicht keine reale 50.000-URL-Grenze; Teilung und Limits sind
zusätzlich gezielt über verkleinerte Grenzen geprüft.
