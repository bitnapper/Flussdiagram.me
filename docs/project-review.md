# Projektprüfung vom 1. Oktober 2026

Historischer Prüfstand. Aktuelle Befunde und spätere Änderungen stehen in der
[Projektprüfung vom 11. Oktober 2026](project-review-2026-10-11.md).
Die unten genannten Testzahlen und Folgearbeiten beschreiben den damaligen Stand;
inhaltsgeprüfte inkrementelle Builds sind inzwischen umgesetzt.

Geprüft wurde der vollständige Quellbaum von `main` nach PR #262: Python-Module, CLI-Einstiegspunkte, Overpass-/PBF-Erfassung, Modell- und Artefaktverträge, Browserressourcen, Paketinhalt, Tests, CI, Betriebsskripte und die vorhandene Dokumentation. Die Prüfung verwendet lokale Fixtures, installierte Paketressourcen und simulierte Transfer-/Download-Befehle. Sie ersetzt keinen vollständigen Deutschland-PBF-Build und keine Prüfung der produktiven nginx-Konfiguration.

## Bereinigt

| Bereich | Befund und Änderung |
| --- | --- |
| Manpages | Acht Seiten, Generator, Editable-Installer, Dokumentation, Tests, `MANIFEST.in` und die Setuptools-Installation entfernt. Optionen bleiben über `--help` aller acht Programme verfügbar. |
| Schriften | Unbenutzte Libertinus-TTF-Vorschau samt eigener Lizenz-/Erklärdateien entfernt. Aktive OTF-Schriften und ihre Lizenz bleiben im Paket. Schriftprüfung auf die tatsächlich ausgelieferten Dateien umgestellt. |
| SVG | Tote Standard-CSS-Regel für die früheren Chevron-Halblinien entfernt. Der Webclient behält die Regel zur Darstellung bereits erzeugter älterer SVGs. Überleitungs-Infoboxen zeigen wieder vorhandene Quell-/Zielgewässer mit OSM-Link, während die sichtbaren Labels nur den Gewässernamen enthalten. |
| HTML | Fehlendes Favicon auf der Datenschutzseite ergänzt. Aktuelle Impressums- und Kontaktlinks erhalten. |
| SEO | Große Sitemaps werden nach URL-Anzahl und UTF-8/XML-Bytegröße aufgeteilt. Der Index liegt weiter unter `sitemap.xml`; obsolete generierte Teildateien werden entfernt. Eigene Sitemap-Dateien bleiben erhalten. |
| Tests | Veraltete Erwartungen an die Schriftvorschau, Überleitungslabel und Fehlermeldung zur River-ID korrigiert. Keine Tests mehr ausgeklammert. |
| Build/Upload | Vorhandenen Apprise-Wrapper in die Root-Skripte eingebunden. Status und Fehlermeldungen bleiben erhalten; Upload setzt einen vorbereiteten Build voraus und verwendet einen Ordner statt eines Wildcards. `--resume` ist im Build-Skript opt-in. |
| PBF-Update | HTTP-Fehler brechen ab. Erfolgreiche, nicht leere temporäre Downloads ersetzen atomar die vorherige Datei; fehlerhafte Teilstücke werden entfernt. Bereits abgeschlossene Downloads bleiben bei späterem Fehler erhalten. |
| Paketprüfung | Installiertes Wheel außerhalb des Checkouts geprüft, einschließlich aller acht CLI-Einstiegspunkte. Der Smoke-Test installiert deklarierte Abhängigkeiten auch dann, wenn er aus einer virtuellen Umgebung gestartet wird. Er prüft das Fehlen von Manpages und Vorschau-Schriften im Wheel. |
| CI | Python 3.10 als deklarierte Mindestversion und Python 3.12 als Matrix; Syntaxprüfung aller Shell-Skripte. |
| Dokumentation | SVG-Dateinamen der Testserie, ein Web-SVG pro Regionalgewässer, OSM-only-Identitäten, Kacheln statt GeoJSON-Prefetch, aktuelle Schriften, Resume-Grenzen und Benachrichtigungen abgeglichen. |

## Validierung

Die komplette lokale Testsuite besteht: 267 Tests, ohne Ausschlüsse. Darunter prüfen neue Fälle fehlgeschlagene und erfolgreiche PBF-Downloads, das unveränderte Upload-Ziel und den Exitstatus, eine fehlende Build-Ausgabe, die ausdrückliche Resume-Auswahl sowie Sitemap-Grenzen und das Aufräumen alter Teile. Zusätzlich werden Shell-/JavaScript-Syntax, lokale Dokumentationslinks und das installierte Wheel geprüft. Die Python-3.10-Ausführung erfolgt über die erweiterte CI; lokal wurde Python 3.12 verwendet.

Der statische Abgleich der Modulreferenzen ergab keine eindeutig unreferenzierten Python-Top-Level-Funktionen oder ungenutzten Modulimporte. Ähnliche Hilfsfunktionen wurden nicht pauschal zusammengelegt: Erfassung, hydrologische Klassifikation und QA verwenden absichtlich unterschiedliche Auswahlregeln. CLI-Kompatibilitätsaliase und die Fehlerisolierung einzelner Gewässer bleiben erforderlich. Das Design-SVG unter `design/` ist ein bewusst getrenntes Entwurfsartefakt und kein Web-Asset.

## Verbleibende konkrete Punkte

| Priorität | Punkt | Aktueller Umgang |
| --- | --- | --- |
| Hoch | `--resume` prüft keine PBF-Objektänderungen oder Generator-/Renderkonfiguration. | Nach Daten- oder Rendereränderungen ohne Resume bauen; bei rein visuellen Änderungen River-JSON erneut rendern. Eine verlässliche Signatur für inkrementelle Builds ist ein eigener nächster Schritt. |
| Mittel | `rivers.html` enthält das vollständige Gewässerverzeichnis in einer HTML-Datei. | Für Deutschland und größere Builds paginieren; die interaktive Karte verwendet bereits den kompakten Web-Index und Kacheln. |
| Mittel | Historische Teile von `PROJECT.md` und `SONDERFAELLE.md` enthalten frühere Designüberlegungen und begrenzte hydrologische Heuristiken. | Widersprechende aktuelle Aussagen wurden berichtigt. Als technische Verträge gelten `ARCHITECTURE.md`, die Nutzungsanleitungen und Tests; die historische Sammlung nicht als offene Aufgabenliste verwenden. |
| Vor Ort prüfen | nginx-Header, Komprimierung und produktiver Upload. | In diesem Lauf nicht gegen den Server ausgeführt. `.otf`-Schriften und XML-Sitemaps sind im Cache-Snippet ergänzt; eine bereits installierte Snippet-Datei muss separat aktualisiert und nginx neu geladen werden. |

Deltas und weitere Arbeiten an Höhenrastern bleiben zurückgestellt. Für echte hydrologische Sonderfälle werden weiterhin konkrete River-JSON-/OSM-Beispiele benötigt; dieser Wartungslauf ändert keine Hauptlauf- oder Delta-Heuristiken.

## Anwenden

Nach Übernahme des PR `git pull` und `pip install -e '.[dev]'` ausführen. `flussdiagramme-web-assets dist-harz` aktualisiert Ressourcen und SEO-Dateien eines bestehenden Builds ohne PBF-Neuberechnung. Vor einem erneut gemessenen Wheel-Build vorhandene lokale `build/`- und `*.egg-info`-Zwischenstände entfernen, damit gelöschte Ressourcen nicht aus alten Build-Kopien übernommen werden.

Früher durch den entfernten Editable-Installer angelegte Manpage-Links in einer eigenen `.venv/share/man/man1/` werden durch `git pull` nicht automatisch entfernt; dort die zum Projekt gehörenden alten Links entfernen. Neu erzeugte Wheels enthalten keine Manpages mehr. Eigene Änderungen an lokalen Build-/Upload-Skripten vor dem Pull mit dem PR vergleichen; PBFs und Ausgabeordner werden vom Wartungs-PR nicht gelöscht.
