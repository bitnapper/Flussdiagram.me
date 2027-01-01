# Archiv der Rust-Migration

Die Berichte, Patches und Prüfskripte dokumentieren den jeweiligen Stand der
[Migration](../rust-migration.md). Die damaligen Befehle und Pfade beziehen
sich auf die zugehörigen Git-Stände. Für aktuelle Builds gilt [REGIONAL.md](../../REGIONAL.md).

Zwei Prüfwerkzeuge lesen weiterhin Referenzdaten direkt aus diesem Verzeichnis.

- [check-native-runtime-profile.py](../../scripts/check-native-runtime-profile.py)
  verwendet [globale Veröffentlichung](native-global-publication-20261020.json)
  und für `--website` zusätzlich [Website-Abschluss](native-website-finalization-20261020.json).
- [check-native-full-region.py](../../scripts/check-native-full-region.py)
  vergleicht den Katalog mit dem [Laufzeitprofil](native-runtime-profile-20261021.json).

Die drei Referenzdateien müssen für diese Prüfungen unter ihren bisherigen Pfaden bleiben.
