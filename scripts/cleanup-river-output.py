#!/usr/bin/env python3
"""List obsolete river directories; remove them only with --delete."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys

RIVER_ID = re.compile(r'[QRW][1-9][0-9]*')


def active_ids(data):
    if not isinstance(data, dict) or data.get('schema_version') != 1 or not isinstance(data.get('rivers'), list):
        raise ValueError('Manifest fehlt oder hat ein ungültiges Format')
    ids = set()
    for entry in data['rivers']:
        if not isinstance(entry, dict):
            raise ValueError('Ungültiger Manifest-Eintrag')
        identity = entry.get('river_id') or entry.get('wikidata_id')
        if not isinstance(identity, str) or not RIVER_ID.fullmatch(identity):
            raise ValueError('Ungültige Gewässer-ID im Manifest')
        if identity in ids:
            raise ValueError('Doppelte Gewässer-ID im Manifest')
        ids.add(identity)
    return ids


def directory_size(path):
    total = 0
    for directory, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            item = Path(directory) / name
            if item.is_symlink():
                raise ValueError('enthält Symlink')
        for name in files:
            total += (Path(directory) / name).stat().st_size
    return total


def cleanup(output, delete=False):
    output = Path(output).resolve()
    manifest = output / 'manifest.json'
    rivers = output / 'rivers'
    if manifest.is_symlink() or rivers.is_symlink() or not rivers.is_dir():
        raise ValueError('Manifest und Gewässerordner müssen lokale reguläre Buildpfade sein')
    original = manifest.read_bytes()
    ids = active_ids(json.loads(original))
    if delete and not ids:
        raise ValueError('Leeres Manifest: Löschen verweigert; Auswahl und Build zuerst prüfen')
    candidates = []
    for path in sorted(rivers.iterdir()):
        if path.name in ids:
            continue
        if path.is_symlink() or not path.is_dir() or not RIVER_ID.fullmatch(path.name):
            print(f'Übersprungen: {path.name} (kein reguläres Gewässerverzeichnis)')
            continue
        try:
            size = directory_size(path)
        except ValueError as error:
            print(f'Übersprungen: {path.name} ({error})')
            continue
        candidates.append((path, size, path.stat().st_ino))
    for path, size, _inode in candidates:
        print(f'{path.name}: {size / 1048576:.2f} MiB')
    total = sum(size for _path, size, _inode in candidates)
    print(f'{len(candidates)} überzählige Gewässerverzeichnisse, {total / 1048576:.2f} MiB Dateigröße.')
    if not delete:
        print('Nur Vorschau; keine Dateien gelöscht. Zum Entfernen --delete verwenden.')
        return
    if manifest.read_bytes() != original or rivers.is_symlink():
        raise ValueError('Buildpfade oder Manifest während der Prüfung verändert; abgebrochen')
    for path, _size, inode in candidates:
        if path.is_symlink() or not path.is_dir() or path.stat().st_ino != inode:
            raise ValueError(f'Verzeichnis während der Prüfung verändert: {path.name}')
    for path, _size, _inode in candidates:
        shutil.rmtree(path)
        print(f'Gelöscht: {path.name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='Buildordner mit aktuellem manifest.json')
    parser.add_argument('--delete', action='store_true', help='angezeigte überzählige Gewässerverzeichnisse endgültig entfernen')
    args = parser.parse_args()
    try:
        cleanup(args.output, args.delete)
    except (OSError, ValueError) as error:
        print(f'Fehler: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
