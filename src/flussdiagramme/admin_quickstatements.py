"""Combine reviewed local exports without changing CREATE/LAST associations."""
from functools import lru_cache

from .admin_wikidata_osm import created_osm_objects


def commands(stream):
    for line in stream:
        if line.strip():
            yield line.strip()


@lru_cache(maxsize=2048)
def command_count(path, revision):
    # The job list is polled repeatedly. Only reopen a file if its stat changed.
    with path.open(encoding='utf-8') as stream:
        return sum(1 for _ in commands(stream))


def combine(paths):
    lines = []
    seen = set()
    creations = {}
    for path in paths:
        with path.open(encoding='utf-8') as stream:
            block = []
            for line in commands(stream):
                if line == 'CREATE':
                    if block:
                        append_creation(block, creations, lines)
                    block = [line]
                elif block:
                    block.append(line)
                elif line not in seen:
                    seen.add(line)
                    lines.append(line)
            if block:
                append_creation(block, creations, lines)
    return dict(count=len(lines), text='\n'.join(lines) + ('\n' if lines else ''))


def append_creation(block, creations, lines):
    # A CREATE can also be followed by Q…|P…|LAST. Keep the whole block together.
    target, = created_osm_objects('\n'.join(block))
    if target in creations:
        if creations[target] != block:
            raise ValueError(f'Abweichende Neuanlagen für {target[0]}/{target[1]}. '
                             'Bitte die Exporte prüfen und einen aus der Sammlung entfernen.')
        return
    creations[target] = block
    lines.extend(block)
