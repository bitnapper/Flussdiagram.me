"""Private, per-output decisions shared with the regional Rust build."""
import fcntl
import json
import os
import re
import tempfile
from hashlib import sha256

from .admin_config import ConfigConflict
from .admin_reports import identity
from .build_deferrals import DEFERRALS


LIMIT = 64 * 1024 * 1024


def _read(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('Ungültiger Review-State-Pfad')
    if path.exists():
        with path.open('rb') as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError('Review-State zu groß')
        state = json.loads(raw)
    else:
        raw = b''
        state = dict(schema_version=1, rivers={})
    if not isinstance(state, dict) or state.get('schema_version') != 1 or not isinstance(state.get('rivers'), dict):
        raise ValueError('Ungültiger Review-State')
    state.setdefault('decisions', DEFERRALS.copy())
    state.setdefault('annotations', {})
    if not isinstance(state['annotations'], dict) or not isinstance(state['decisions'], dict):
        raise ValueError('Ungültige Zurückstellungen')
    for ident, decision in state['decisions'].items():
        if (not identity(ident) or not isinstance(decision, dict) or set(decision) != {'category', 'reason'}
                or not all(isinstance(value, str) and value for value in decision.values())
                or not isinstance(state['annotations'].get(ident, {}), dict)
                or not isinstance(state['rivers'].get(ident, {}), dict)):
            raise ValueError('Ungültige Zurückstellung')
    return state, sha256(raw).hexdigest()


def _rows(project, state, selected):
    wanted = set(state['decisions'])
    if selected:
        wanted.add(selected)
    objects = {row['identity']: row for row in project.rows
               if row['identity'] in wanted and row['key'] == 'object:' + row['identity']}
    results = []
    for ident in wanted:
        row = objects.get(ident, {})
        decision = state['decisions'].get(ident)
        if decision is None and not row:
            raise ValueError('Kein bekanntes Fließgewässer')
        annotation = state['annotations'].get(ident, {})
        name = row.get('name') or annotation.get('name') or DEFERRALS.get(ident, {}).get('reason', '').split(':')[0] or ident
        status = 'pending'
        current = None
        baseline = state['rivers'].get(ident, {}).get('data_fingerprint')
        if baseline and row.get('status') in ('deferred', 'review_required'):
            status = 'deferred'
            if row['status'] == 'review_required':
                review = project.details.read(row['details']).get('review') or {}
                if baseline != review.get('current_data_fingerprint'):
                    status = 'review_required'
                    if baseline == review.get('reviewed_data_fingerprint'):
                        current = review.get('current_data_fingerprint')
        results.append(dict(id=ident, name=name, status=status, current=current, present=bool(row),
                            active=decision is not None, note=annotation.get('note', ''),
                            **(decision or dict(category='incomplete_mapping', reason=''))))
    return sorted(results, key=lambda r: (r['category'], r['name'].casefold(), r['id']))


def _edit(state, body, row):
    ident = row['id']
    action = body['action']
    if action == 'remove' and row['active']:
        del state['decisions'][ident]
        state['annotations'].pop(ident, None)
        state['rivers'].pop(ident, None)
        return
    if action not in ('save', 'accept'):
        raise ValueError('Ungültige Aktion')
    category, reason, note = (body.get(k) for k in ('category', 'reason', 'note'))
    if (not all(isinstance(s, str) for s in (category, reason, note))
            or not category.strip() or len(category) > 80 or not reason.strip()
            or len(reason.encode()) > 4096 or len(note) > 2000):
        raise ValueError('Kategorie und Begründung erforderlich, maximal 2000 Zeichen für Notizen')
    if action == 'accept':
        if not row['current'] or row['current'] != body.get('current') or not re.fullmatch('[a-f0-9]{64}', row['current']):
            raise ConfigConflict('Prüfstand geändert. Bitte neu laden.')
        state['rivers'][ident] = dict(data_fingerprint=row['current'])
    state['decisions'][ident] = dict(category=category.strip(), reason=reason.strip())
    state['annotations'][ident] = dict(name=row['name'], note=note.strip())


def deferrals(project, selected=None, body=None):
    project.reload()
    path = project.root.with_name(project.root.name + '-review-state.json')
    if body is not None:
        selected = body['id']
    if (selected is not None or body is not None) and not identity(selected):
        raise ValueError('Ungültige Gewässerkennung')
    with project.lock:
        if body is None:
            state, revision = _read(path)
            return dict(revision=revision, rows=_rows(project, state, selected))
        # Use the same nonblocking file lock as Rust's File::try_lock.
        fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'r+b') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ConfigConflict('Build bearbeitet den Prüfstand. Bitte später erneut versuchen.') from None
            state, revision = _read(path)
            if revision != body['revision']:
                raise ConfigConflict('Zurückstellungen geändert. Bitte neu laden.')
            row = next(r for r in _rows(project, state, selected) if r['id'] == selected)
            _edit(state, body, row)
            raw = (json.dumps(state, ensure_ascii=False, indent=2) + '\n').encode()
            if len(raw) >= LIMIT:
                raise ValueError('Review-State zu groß')
            with tempfile.TemporaryDirectory(dir=path.parent) as directory:
                temp = os.path.join(directory, path.name)
                with open(temp, 'xb') as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(raw)
                os.replace(temp, path)
            return dict(ok=True)
