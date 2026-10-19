# Modell-QA auf dem noch gehaltenen Batch-Datensatz

Aufbauend auf [nativer Cachevorbereitung](native-cache-preparation.md) berechnet
Batch-Schema 118 die Modell-QA vor Freigabe des nativen Gewässerdatensatzes.
Die bisherige Veröffentlichung hat diesen Datensatz bereits aus Rust nach Python
exportiert und für `model_qa` (Schema 88) nochmals nach Rust zurückgeschickt.
Der neue Pfad verwendet die geordneten nativen Records unmittelbar. Er nutzt
denselben QA-Algorithmus und dieselbe Projektion des fertigen Modells/Graphs;
Findings, Reihenfolge, Diagnostik-Provenance und Fehlermeldungen bleiben maßgeblich.

## Vertrag und Besitz

`dataset_regional_model_batch` akzeptiert optional `prepare_qa: true` mit
Schema 118 und `include_graph: true`. Ohne diese Option bleiben die bisherigen
Schemas 85/86 und Ergebnisformen bestehen. Bei erfolgreichen Jobs enthält die
Ergebniszeile zusätzlich `qa` im bestehenden Findings-Schema 1. Die QA-Zeit
steht unter `phase_seconds.qa`. Serielle und parallele Ausführung verwenden
dieselbe Implementierung, bevor der Job-Datensatz freigegeben wird.

Die gehaltenen Werte enthalten weiterhin ausschließlich `graph` und `model`.
Es gibt weder einen neuen dauerhaften QA-Cache noch zusätzliche Dataset-Handles.
Die Findings sind Teil der vorübergehenden Batch-Antwort. Ihre Antwortgröße und
der Prozessbaum-RSS werden mitgemessen; das Retained-Cachebudget ist weiterhin
keine Begrenzung sämtlicher temporärer Allokationen oder des Prozess-RSS.

Fehler der QA scheitern wie andere fachliche Jobfehler am betroffenen Job und
geben dessen Zustand frei. Python ordnet Findings nur nach Prüfung von Gewässer,
Retained-Key und Antwortschema zu; der bestehende Finding-Decoder prüft Inhalte
und Provenance. Bei ungültigen Findings wird nicht auf einen neuen vollständigen
QA-Aufruf ausgewichen. Alle bestätigten Batch-Ergebnisse werden vor der
Finding-Verarbeitung als eigene Handles erfasst, damit ein früher Fehler keine
späteren Modelle desselben Batches liegen lässt.

## Integration und verbleibende Grenze

Die native, PBF-eigene Regionalvorbereitung aktiviert die vorbereitete QA bei
nativen Modellbatches. Python-/Compare-Referenz und bisherige nicht vorbereitete
QA-Schnittstellen bleiben erhalten. Der bestehende Decoder verarbeitet die
Findings, schreibt `metadata.qa_findings` in derselben Reihenfolge und erhält
Provenance aus dem Python-Modell. Die öffentlichen JSON-/GeoJSON-/SVG-Verträge
sowie die gehaltenen Modell-/Graphformate ändern sich nicht.

Dieser Schritt entfernt die vollständige Python→Rust-Rückübertragung für QA.
Er entfernt noch nicht den Rust→Python-Export der Gewässerdaten für andere
Veröffentlichungsadapter. Ebenso bleibt die Python-Modellrekonstruktion bestehen.
Die QA-Rechnung wird vorgezogen, nicht ersatzlos gestrichen: Die neue native
Batchphase muss beim Vergleich zusammen mit der verbleibenden Python-QA-Phase
betrachtet werden.

## Kontrollmessung

`scripts/profile-native-core.py --legacy-qa-handoff` aktiviert ausschließlich im
Messprozess den bisherigen QA-Aufruf mit derselben Quelle, Binärdatei, nativer
Cachevorbereitung und denselben Render-Fingerprints. Die Vergleichsvariante lässt
diesen Schalter weg. Die Funktionalität wird über vollständige Dateien, Findings,
Render-State, Cachetreffer und gehaltene Zustände geprüft; Transportabbau allein
belegt noch keinen Gesamtzeit- oder Speichergewinn.

## Funktionale Prüfung

[Lokaler Prüfnachweis](migration-proofs/full-suite-schema118-20261019.json):
12.047 Python-Tests, darunter 21 neue Prüfungen der vorbereiteten QA; 78 Rust-Tests,
fmt, Clippy mit `-D warnings` und installierter Wheel-Smoke-Test. Die gezielte
Teilmenge umfasst 117 Tests. Sie vergleicht die Findings des direkten nativen
Datensatzadapters mit dem bisherigen QA-Aufruf für acht Referenzfälle in beiden
Batch-Modi. Vollständige Veröffentlichungen bleiben bytegleich, die Rückübertragung
ist im Test verboten, inkrementelle Treffer werden wiederverwendet, Caller-/Worker-
Zustände bleiben nach Fehlern erhalten und ein Folgelauf funktioniert.
