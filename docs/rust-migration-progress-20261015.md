# Einschätzung des Portierungsstands am 15. Oktober 2026

Das Gesamtziel ist die vollständige Ablösung von Python gemäß `rust-migration.md`, einschließlich Orchestrierung und produktiver Abnahme. Der geprüfte Entwicklungsstand liegt nach fachlichem Umfang bei **ungefähr 80 Prozent**, mit einer Unsicherheit von etwa **±10 Prozentpunkten**.

Dies ist eine technische Einschätzung der abgedeckten Funktionsbereiche. Sie ist weder aus Zeilenzahlen noch aus Testanzahlen berechnet und gibt keinen verbleibenden Zeitanteil an. Die letzten Integrations- und Abnahmearbeiten können überproportional aufwendig sein. PR #424 und #425 sind gemergt. Die SVG-Vervollständigung und die erste native Modellkomposition zählen zum implementierten Entwicklungsstand; Python bleibt produktiver Standard.

| Bereich | Stand und verbleibende Arbeit |
| --- | --- |
| Graph, Hauptlauf, Hydrologie | Weitgehend nativ umgesetzt: Graph-/Pfadauswahl, Quellen, Mündungen, Passagen, Seitenläufe, Transfers, Klassifikation und Modellfinalisierung. Python-Adapter und Referenzpfade bestehen weiter. |
| Modelle und statische Artefakte | Native Modell-JSON-/GeoJSON-, Metadaten-/QA-, Katalog-/Kachel- und verbundene-Gewässer-Bausteine liegen vor. Integration und Veröffentlichung bleiben teilweise in Python. |
| Diagramme | Renderplanung aller drei Flusslayouts und radiale SVGs sind nativ. Der vollständige Fluss-SVG-Schreiber einschließlich Nebenarm-/Terminaltexten, Links, Debugkarten und Montage ist ebenfalls nativ implementiert und gegen Python geprüft. Der aufrufende Python-Code liest Optionen und Stylesheets; der native Plan wird derzeit noch doppelt berechnet. |
| Laufzeit und Orchestrierung | Persistenter Worker mit Timeout, Prozessgruppenabbruch, geordneten Anfragen und nativen PBF-/Graph-Handles ist geprüft. Gehaltene Hauptpfadauswahl und erster Modellanfang sind vollständig regressionsgeprüft; Passagen-/Ereigniskomposition und Datensatzrevisionen sind als Folgestufe implementiert. Vollständige native Modellkomposition ohne Python-Paketierung, regionale Ressourcen-/Cache-Steuerung sowie übrige Regional-, Metadaten-, QA-, Einzugsgebiets- und Wikidata-CLI-Arbeit bleiben offen. Vorhandene native Einzelbausteine ersetzen noch keinen vollständig nativen Gesamtlauf. |
| Produktionsabnahme | Große reale PBF-/Regionalbuilds, Gesamtzeit und Spitzen-RAM, Installation/Runtime-Verteilung und visuelle Regressionen müssen vor dem Standardwechsel abgenommen werden. GitHub-CI startet derzeit keine Jobs auf einem Runner. |

Maßgebliche Nachweise: `rust-migration-status-20261014.md`, `pipeline-backends-migration.md`, die einzelnen Migrationsdokumente und `migration-proofs/`. Historische Restarbeitsangaben in älteren Stufen sind durch spätere Stufen teilweise erledigt; die aktuelle Restliste am Ende des Statusdokuments bleibt maßgeblich.

Python bleibt Standard. Eine belastbare Aussage „fertig“ setzt den nativen Gesamtpfad und dessen Abnahme voraus, nicht nur bytegleiche Ausgaben einzelner Worker-Aufrufe.
