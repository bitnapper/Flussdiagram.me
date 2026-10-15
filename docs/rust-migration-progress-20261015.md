# Einschätzung des Portierungsstands am 15. Oktober 2026

Das Gesamtziel ist die vollständige Ablösung von Python gemäß `rust-migration.md`, einschließlich Orchestrierung und produktiver Abnahme. Der geprüfte Entwicklungsstand liegt nach fachlichem Umfang bei **ungefähr 75 Prozent**, mit einer Unsicherheit von etwa **±10 Prozentpunkten**.

Dies ist eine technische Einschätzung der abgedeckten Funktionsbereiche. Sie ist weder aus Zeilenzahlen noch aus Testanzahlen berechnet und gibt keinen verbleibenden Zeitanteil an. Die letzten Integrations- und Abnahmearbeiten können überproportional aufwendig sein. Änderungen im offenen PR #424 zählen zum implementierten Entwicklungsstand; sie sind noch nicht als produktiver Standard freigegeben.

| Bereich | Stand und verbleibende Arbeit |
| --- | --- |
| Graph, Hauptlauf, Hydrologie | Weitgehend nativ umgesetzt: Graph-/Pfadauswahl, Quellen, Mündungen, Passagen, Seitenläufe, Transfers, Klassifikation und Modellfinalisierung. Python-Adapter und Referenzpfade bestehen weiter. |
| Modelle und statische Artefakte | Native Modell-JSON-/GeoJSON-, Metadaten-/QA-, Katalog-/Kachel- und verbundene-Gewässer-Bausteine liegen vor. Integration und Veröffentlichung bleiben teilweise in Python. |
| Diagramme | Renderplanung aller drei Flusslayouts, radiale SVGs und große Teile der Flussgeometrie sind nativ. Passagen und Hauptlauf-Ereigniselemente besitzen native Fragmente. Offen sind unter anderem weitere Beschriftungen und Interaktionen, Wasserweg-Links, Debugkarten, Styles und die vollständige Fluss-SVG-Montage. |
| Laufzeit und Orchestrierung | Persistente native Modell-/PBF-Orchestrierung ohne vollständigen JSON-Rücktransport, Ressourcen-/Abbruch-/Cache-Verhalten sowie übrige Regional-, Metadaten-, QA-, Einzugsgebiets- und Wikidata-CLI-Arbeit bleiben offen. Vorhandene native Einzelbausteine ersetzen noch keinen vollständig nativen Gesamtlauf. |
| Produktionsabnahme | Große reale PBF-/Regionalbuilds, Gesamtzeit und Spitzen-RAM, Installation/Runtime-Verteilung und visuelle Regressionen müssen vor dem Standardwechsel abgenommen werden. GitHub-CI startet derzeit keine Jobs auf einem Runner. |

Maßgebliche Nachweise: `rust-migration-status-20261014.md`, `pipeline-backends-migration.md`, die einzelnen Migrationsdokumente und `migration-proofs/`. Historische Restarbeitsangaben in älteren Stufen sind durch spätere Stufen teilweise erledigt; die aktuelle Restliste am Ende des Statusdokuments bleibt maßgeblich.

Python bleibt Standard. Eine belastbare Aussage „fertig“ setzt den nativen Gesamtpfad und dessen Abnahme voraus, nicht nur bytegleiche Ausgaben einzelner Worker-Aufrufe.
