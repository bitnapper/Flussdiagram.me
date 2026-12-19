# Kanal- und Fischpassflächen (#742)

Die vorhandene Modellklassifikation unterscheidet die Flächen unabhängig von
ihrem Namen und davon, ob sie als geschlossener Way oder Multipolygon vorliegen:

| OSM-Tags | Behandlung |
| --- | --- |
| `natural=water`, `water=canal` | Fließgewässerfläche/Flussbett; keine stehende Gewässerpassage, kein Quell- oder Mündungssee |
| `natural=water`, `water=fish_pass` | Fischpass-Ereignis bei nachgewiesenem Kontakt; keine stehende Gewässerpassage und kein Quell- oder Mündungssee |
| `natural=water`, `water=lake` | Stehendes Gewässer; bleibt als positive Kontrolle erhalten |

Die Regeln greifen im Python- und nativen Modellpfad sowie bei der Veröffentlichung
verbundener stehender Gewässer. Auch der native Pfad auf einem bereits gehaltenen
vollständigen Datensatz schließt Kanal- und Fischpassflächen selbstständig aus;
er ist dafür nicht auf die Python-Vorfilterung angewiesen.

Für Fischpass-Ereignisse gilt die vorhandene Option `show_fish_passes`. Ein Loch
im Multipolygon oder eine Fläche ohne Kontakt erzeugt kein Fischpass-Ereignis.
Die Wiederverwendung eines Fischsymbols über SVG-`defs`/`use` ist keine zweite
sichtbare Ereignisinstanz. Die Sichtbarkeitsprüfung zählt deshalb nur Elemente
außerhalb von `defs`.

Die Regeln waren vor dieser Absicherung bereits implementiert. Die Änderungen
zu #742 ergänzen die Regressionen und korrigieren die veraltete Symbolzählung;
sie führen keine zusätzliche Produktionsklassifikation ein.

```sh
FLUSSDIAGRAMME_TEST_RUST_COMMAND=rust/catalogue-geometry/target/debug/flussdiagramme-catalogue-geometry \
  python -m pytest -q tests/test_watercourse_area_passages.py tests/test_fish_pass_areas.py tests/test_water_area_classification_742.py
```

Bei gespeicherten älteren Modellen erfolgt die erneute Klassifikation über
**Aus PBF neu berechnen**. Ein reines SVG-Neurendern verwendet die bereits im
Modell gespeicherte Klassifikation.
