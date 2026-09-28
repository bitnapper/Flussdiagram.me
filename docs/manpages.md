# Manpages

Die acht Kommandozeilenprogramme besitzen eigene Handbuchseiten im Format `man(7)`, Abschnitt 1. Ein Wheel installiert sie in `share/man/man1` des jeweiligen Python-Präfixes. Setuptools installiert bei `pip install -e '.[dev]'` diese zusätzlichen Dateien nicht; für die übliche virtuelle Entwicklungsumgebung einmal die eingecheckten Seiten verlinken:

```sh
.venv/bin/python scripts/install-editable-manpages.py
```

Danach lassen sie sich anzeigen:

```sh
man -M "$(.venv/bin/python -c 'import sys; print(sys.prefix + "/share/man")')" riverfahrplan-regional-build
```

Für die normale Manpage-Suche kann das `share/man`-Verzeichnis der Umgebung zu `MANPATH` hinzugefügt werden. Ohne Installation ist `man -M ./man riverfahrplan-regional-build` möglich. Der Verlinkungsschritt überschreibt keine fremden Seiten und kann erneut ausgeführt werden.

Die Optionsabschnitte werden aus den tatsächlichen `argparse`-Parsern erzeugt. Nach Änderungen der CLI die Seiten aktualisieren und die Prüfung ausführen:

```sh
.venv/bin/python scripts/generate-manpages.py
.venv/bin/python -m pytest -q tests/test_manpages.py
```

Beispiele, Synopsis und Beschreibung im Generator ergänzen, wenn sich die Verwendung eines Programms ändert. Der Test erkennt nicht nachgezogene Optionsabschnitte.
