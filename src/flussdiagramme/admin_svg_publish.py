"""Bind an SVG preview to its inputs and replace exactly one reviewed artifact."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from xml.etree import ElementTree

from .admin_reports import AdminProject, read_json, safe_file
from .admin_rebuild import build_lock, digest, write_json


def svg(data):
    if len(data) > 32 * 1024 * 1024 or b'<!doctype' in data.lower() or b'<!entity' in data.lower():
        raise ValueError('SVG ist zu groß oder enthält XML-Deklarationen mit Entitäten')
    try:
        element = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise ValueError('Ungültiges SVG') from exc
    if element.tag != '{http://www.w3.org/2000/svg}svg':
        raise ValueError('SVG mit gültigem Namensraum erforderlich')
    return element


def state(project, ident):
    entry = project.entries[ident]
    kinds = ['river_json', 'svg'] + (['geojson'] if entry.get('entity_kind') == 'waterbody' else [])
    paths = [project.artifact(ident, kind) for kind in kinds]
    if len(set(paths)) != len(paths) or paths[1].suffix != '.svg':
        raise ValueError('SVG-Ziel und Modelldateien müssen getrennte Artefakte sein')
    for key, other in project.entries.items():
        relative = other.get('artifacts', {}).get('svg')
        if key != ident and isinstance(relative, str) and Path(os.path.normpath(project.site / relative)) == paths[1]:
            raise ValueError('SVG-Ziel wird von mehreren Gewässern verwendet')
    return dict(build=str(project.root), identity=ident,
        manifest=digest(project.site / 'manifest.json'),
        files={kind: dict(path=str(project.artifact(ident, kind).relative_to(project.root)),
                         sha256=digest(project.artifact(ident, kind))) for kind in kinds})


def prepare(project, ident, directory):
    """Older/missing SVGs can still be previewed, but have no adoption button."""
    try:
        source = state(project, ident)
    except (ValueError, KeyError):
        return {}
    write_json(directory / 'svg-source.json', source)
    try:
        attrs = svg(project.artifact(ident, 'svg').read_bytes()).attrib
    except ValueError:
        return {}
    return {key: attrs[key] for key in ('data-embedded', 'data-waterway-link-mode') if key in attrs}


def finish(project, ident, directory):
    path = directory / 'svg-source.json'
    if not path.is_file():
        return
    source = read_json(path)
    if state(project, ident) != source or digest(directory / 'model.json') != source['files']['river_json']['sha256']:
        raise ValueError('SVG-Eingaben während des Renderns geändert; neue Vorschau erforderlich')
    if 'geojson' in source['files'] and digest(directory / 'geometry.geojson') != source['files']['geojson']['sha256']:
        raise ValueError('SVG-Geometrie während des Renderns geändert')
    preview = safe_file(directory, 'preview.svg')
    svg(preview.read_bytes())
    write_json(directory / 'svg-review.json', dict(schema_version=1, source=source, svg_sha256=digest(preview)))


def proof(root, directory, ident):
    value = read_json(safe_file(directory, 'svg-review.json'))
    if (value.get('schema_version') != 1 or value.get('source', {}).get('build') != str(root)
            or value.get('source', {}).get('identity') != ident):
        raise ValueError('SVG-Vorschau gehört nicht zu diesem Build und Gewässer')
    preview = safe_file(directory, 'preview.svg').read_bytes()
    if sha256(preview).hexdigest() != value.get('svg_sha256'):
        raise ValueError('SVG-Vorschau seit der Prüfung verändert; neu rendern')
    svg(preview)
    return value, preview


def _replace(path, data, mode):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            os.fchmod(stream.fileno(), mode)
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _backup(directory, original):
    # Publish only a complete backup and never overwrite an existing one.
    with tempfile.TemporaryDirectory(dir=directory) as staging:
        path = Path(staging) / 'previous.svg'
        with path.open('xb') as backup:
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
        os.link(path, directory / 'previous.svg')


def publish(root, source_dir, directory, ident):
    root, source_dir, directory = Path(root).resolve(), Path(source_dir).resolve(), Path(directory).resolve()
    with build_lock(root, exclusive=True):
        project = AdminProject(root)
        review, preview = proof(root, source_dir, ident)
        if state(project, ident) != review['source']:
            raise ValueError('Build, Modell, Geometrie oder Ziel-SVG seit der Vorschau geändert; neu rendern')
        target = project.artifact(ident, 'svg')
        original = target.read_bytes()
        if sha256(original).hexdigest() != review['source']['files']['svg']['sha256']:
            raise ValueError('Ziel-SVG während der Übernahme geändert')
        receipt_path = directory / 'svg-published.json'
        receipt = dict(schema_version=1, preview_job=source_dir.name, published=datetime.now(timezone.utc).isoformat(),
                       source=review['source'], svg_sha256=review['svg_sha256'])
        if original == preview:
            write_json(receipt_path, dict(receipt, phase='unchanged'))
            return False
        try:
            original_attrs = svg(original).attrib
        except ValueError:
            original_attrs = {}
        preview_attrs = svg(preview).attrib
        if any(preview_attrs.get(key) != original_attrs[key] for key in
               ('data-embedded', 'data-waterway-link-mode') if key in original_attrs):
            raise ValueError('SVG-Vorschau passt nicht zum Einbettungs- oder Linkmodus des Ziels')
        _backup(directory, original)
        write_json(receipt_path, dict(receipt, phase='prepared'))
        # Recheck after staging the receipt/backup to catch ordinary external edits too.
        if state(project, ident) != review['source']:
            raise ValueError('Build während der SVG-Übernahme geändert')
        _replace(target, preview, target.stat().st_mode & 0o777)
        write_json(receipt_path, dict(receipt, phase='applied'))
        return True


def applied(root, source_dir, directory, ident):
    """Reconcile a commit even if the process stopped after its atomic rename."""
    receipt_path = Path(directory) / 'svg-published.json'
    if not receipt_path.is_file():
        return None
    root = Path(root).resolve()
    with build_lock(root, exclusive=True):
        receipt = read_json(safe_file(Path(directory), 'svg-published.json'))
        review, _ = proof(root, Path(source_dir), ident)
        if (receipt.get('schema_version') != 1 or receipt.get('source') != review['source']
                or receipt.get('svg_sha256') != review['svg_sha256'] or receipt.get('preview_job') != Path(source_dir).name):
            raise ValueError('Ungültiger SVG-Übernahmebeleg')
        original_hash = review['source']['files']['svg']['sha256']
        if receipt.get('phase') == 'unchanged':
            return receipt['published'] if original_hash == review['svg_sha256'] else None
        if receipt.get('phase') == 'prepared':
            # Older versions prepared a receipt even for identical previews.
            # Matching bytes cannot prove that the exchange took place.
            if original_hash == review['svg_sha256']:
                return None
            try:
                current = state(AdminProject(root), ident)
            except (OSError, ValueError, KeyError):
                return None
            if current['files']['svg']['sha256'] != review['svg_sha256']:
                return None
            current['files']['svg']['sha256'] = original_hash
            if current != review['source']:
                return None
            receipt['phase'] = 'applied'
            write_json(receipt_path, receipt)
        return receipt['published'] if receipt.get('phase') == 'applied' else None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--job-dir', type=Path, required=True)
    parser.add_argument('--identity', required=True)
    args = parser.parse_args(argv)
    try:
        changed = publish(args.output, args.source_dir, args.job_dir, args.identity)
        print('Geprüftes SVG übernommen.' if changed else 'SVG bereits identisch. Datei unverändert.', flush=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f'Fehler: {exc}\n')


if __name__ == '__main__':
    main()
