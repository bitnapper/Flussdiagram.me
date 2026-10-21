# Native Niedersachsen-Abnahme ohne Auswahlbegrenzung

Diese Abnahme verwendet den vollständigen Fließgewässerkatalog des eingefrorenen
Niedersachsen-Extrakts vom 15. Oktober 2026. Es werden weder einzelne IDs noch
Bounding-Box-Grenzen übergeben. Die Auswahl umfasst 12.085 Q-/R-/W-Ziele.
Der installierte Rust-Worker und das nicht-editierbar installierte Python-CLI
stammen aus dem zusammengeführten Stand von #517. Der Wrapper delegiert den
produktiven PBF-/Modell-/Veröffentlichungspfad an Rust.

## Ergebnis vom 21. Oktober 2026

Alle drei Läufe sind abgeschlossen: jeweils 12.084 erfolgreiche Gewässer,
0 Renderfehler und die bekannte Zurückstellung von `Q258109`. Der öffentliche
Katalog enthält außerdem 3.134 verbundene Stillgewässer. Die 61.320
öffentlichen Dateien sind nach vollständiger Cache-Wiederverwendung und nach
Reparatur des beschädigten Webindex bytegleich zum frischen Snapshot.
Beide Folgeläufe verwenden alle 12.084 Gewässer wieder; nur der Reparaturlauf
veröffentlicht den Snapshot neu. Alle 96 Referenzdateien und die QA der
32 Vergleichsgewässer stimmen überein. Die nativen Freigabezähler sind jeweils null.

## Prüfvertrag

Drei getrennte CLI-Aufrufe verwenden dieselben PBF-, Binary- und Quellstände:

1. Frischer Ausgabeordner: gesamte Auswahl verarbeiten und vollständig veröffentlichen.
2. `--incremental`: alle erfolgreichen Gewässer und den fertigen öffentlichen
   Snapshot wiederverwenden.
3. `--incremental` nach absichtlicher Beschädigung von `site/web-index.json`:
   Gewässer wiederverwenden und den öffentlichen Snapshot reparieren.

Jeder Abschluss muss exakt dieselben 12.085 Zielkennungen enthalten. Die bekannte
Zurückstellung von `Q258109` bleibt sichtbar; Fehler werden einzeln erfasst und
müssen vor einer Abnahme bewertet werden. Die andere hinterlegte Zurückstellung
`Q91891598` gehört nicht zur Auswahl dieses Extrakts.

Die öffentlichen Dateipfade und sämtliche SHA-256-Inhalte werden zwischen den
drei Läufen vollständig verglichen. Zusätzlich werden 96 JSON-/GeoJSON-/SVG-
Kerndateien und die QA aller 32 Gewässer aus der früheren realen Profilabnahme
verglichen. Der Fließgewässerkatalog muss genau die angeforderte Auswahl enthalten;
seine Diagrammverfügbarkeit muss den Ergebnissen entsprechen. Nach jedem Lauf
müssen die gehaltenen nativen Datensätze/Modelle vollständig freigegeben sein.

Vor und nach jedem Aufruf werden die 497 eingefrorenen Quell-/Test-Blobs,
PBF und Programme erneut geprüft. Das installierte Python-Paket wird außerdem
gegen die Python-Dateien des eingefrorenen Checkouts geprüft. Sperrprogramme
für Python-Unterprozesse sichern die Grenze zum nativen Kern.

## Reproduktion und Nachweis

Der [maschinelle Nachweis](migration-proofs/native-full-region-20261021.json)
enthält den Abschlussstatus, Quellen und Eingabehash, Fortschritt beziehungsweise
Ergebnisse und Reporthashes. Der komprimierte vollständige Erstbericht ist einmal
im unveränderlichen [Erstbuild-Checkpoint](https://github.com/bitnapper/osm-river-fahrplan/blob/1693a13d70ad2623397967627244cb03cf5eefbb/docs/migration-proofs/native-full-region-20261021.json)
gesichert; `fresh_report` im Abschlussnachweis verweist mit Commit, Pfad und
Berichtshash darauf. Die große Datei lässt sich mit `git show COMMIT:PFAD`
auslesen und das dortige Feld `fresh_report.zlib_base64` dekodieren.
Die SHA-256-Prüfsumme der kanonischen öffentlichen Pfad-/Hash-Zuordnung bindet
den gesamten geprüften Snapshot. Die vollständige Zuordnung und die drei
Reports werden außerdem im Arbeitsverzeichnis des Prüflaufs abgelegt.
Ein Zwischenstand mit `completed: false` ist ausdrücklich keine abgeschlossene
Abnahme. Der eingebettete `execution_driver` hält den tatsächlich ausgeführten
Treiber fest; die Skriptfassung im Repository ergänzt konfigurierbare Pfade und
weist nichtleere Fehlerlisten ausdrücklich ab.

Der wiederverwendbare Einstieg ist `scripts/check-native-full-region.py`:

```sh
python3 scripts/check-native-full-region.py \
  --source-root /absolute/frozen-517-checkout \
  --source-manifest /absolute/frozen-source-blobs.json \
  --implementation-commit 13d17597b1bd6e77395a18eb393282768bb2093e \
  --main-commit 78c5a5f6993e8c2eed3fd0f4ebcd1c5732dbbbc6 \
  --installed-runtime /absolute/installed-regional-cli-acceptance \
  --reference-catalogue /absolute/reference-site/catalogue.geojson \
  --osmium /absolute/bin/osmium \
  --pbf /absolute/niedersachsen-261015.osm.pbf \
  --workdir /absolute/new-full-acceptance
```

Das Referenzverzeichnis aus der
[installierten CLI-Abnahme](native-regional-cli.md) enthält `installed/bin/` und
`python-package/`. Der Kataloghash muss zur
[32-Gewässer-Profilabnahme](native-runtime-profile.md) passen. Das neue
Arbeitsverzeichnis darf noch nicht existieren. Der Prüflauf greift nicht auf
Netzwerkdaten zu und lädt keine Website hoch.

## Aussagegrenze

Dies ist eine funktionale Betriebsabnahme für einen vollständigen eingefrorenen
Extrakt. Sie belegt keine vollständige Deutschland-/DACH-Abnahme, keinen
Multi-PBF-Gesamtvergleich, keine Freigabe anderer Betriebssysteme und keinen
allgemeinen Performancegewinn. Die aufgezeichneten Einzelzeiten sind keine
kontrollierte Python/Rust-Messreihe. Dafür müssen gleiche Auswahl, Ressourcen und
Optionen in wiederholten, getrennten Läufen verglichen und Prozessbaum-RSS
mitgemessen werden. Python bleibt als Referenz und Fallback sowie für Catchments,
Datenbeschaffung, Tests und Messhelfer erhalten.
