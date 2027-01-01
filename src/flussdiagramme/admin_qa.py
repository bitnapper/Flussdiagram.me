"""Stream the build report once and page its findings from a temporary index."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile
import weakref

import ijson
from ijson.common import ObjectBuilder


def report_items(path, *, manifest=False):
    """Skip large unrelated arrays and materialize at most one record at a time."""
    sections = {'rivers.item': 'river'}
    if not manifest:
        sections.update({'structural_qa.findings.item': 'structure', 'qa.findings.item': 'structure',
                         'admin_updates.item': 'update'})
    error = 'Ungültiges Manifest' if manifest else 'Ungültiger Build-Bericht'
    rivers_seen = False
    try:
        with path.open('rb') as stream:
            events = ijson.parse(stream, use_float=True)
            if next(events, None) != ('', 'start_map', None):
                raise ValueError(error)
            for prefix, event, value in events:
                if not manifest and prefix == 'completed' and event == 'boolean':
                    yield 'completed', value
                elif prefix == 'rivers':
                    if event == 'start_array' and not rivers_seen:
                        rivers_seen = True
                    elif event != 'end_array':
                        raise ValueError('Ungültige Gewässerliste')
                elif prefix in sections:
                    if event != 'start_map':
                        raise ValueError('Ungültiger Build-Eintrag')
                    builder = ObjectBuilder()
                    builder.event(event, value)
                    for key, kind, part in events:
                        builder.event(kind, part)
                        if key == prefix and kind == 'end_map':
                            break
                    yield sections[prefix], builder.value
            if manifest and not rivers_seen:
                raise ValueError('Ungültiges Manifest')
    except ijson.JSONError as exc:
        raise ValueError(error) from exc


class QaIndex:
    """One private temporary database per report revision, guarded by AdminProject.lock."""

    def __init__(self, report_stamp=None):
        # Row numbers are stable only within the same streamed report.
        self.revision = sha256(repr(report_stamp).encode()).hexdigest()
        self.done = set()
        self.db = sqlite3.connect('', check_same_thread=False)
        self.close = weakref.finalize(self, self.db.close)
        self.codes = {}
        self.db.execute('CREATE TABLE findings (code TEXT, severity TEXT, source TEXT, search TEXT, data TEXT)')

    def add(self, finding, source, river_id=None, name=None):
        if not isinstance(finding, dict) or not finding.get('message'):
            return
        code = str(finding.get('code') or 'unknown')
        severity = str(finding.get('severity') or 'warning')
        ident = river_id or finding.get('wikidata_id')
        row = dict(code=code, severity=severity, source=source, identity=ident, name=name,
                   message=str(finding['message']), object_type=finding.get('object_type'),
                   osm_id=finding.get('osm_id'), details=finding.get('details'))
        search = ' '.join(str(v) for v in row.values() if v is not None).casefold()
        self.codes[code] = self.codes.get(code, 0) + 1
        self.db.execute('INSERT INTO findings VALUES (?,?,?,?,?)',
                        (code, severity, source, search, json.dumps(row, ensure_ascii=False)))

    def finish(self):
        for field in ('code', 'severity', 'source'):
            self.db.execute(f'CREATE INDEX by_{field} ON findings ({field})')
        self.db.commit()
        self.codes = dict(sorted(self.codes.items()))

    def _hide(self, ident):
        row = self.db.execute('SELECT code FROM findings WHERE rowid = ?', (ident,)).fetchone()
        if row:
            self.db.execute('DELETE FROM findings WHERE rowid = ?', (ident,))
            self.codes[row[0]] -= 1
            self.done.add(ident)

    def restore(self, path):
        if not path.is_file():
            return
        state = json.loads(path.read_text(encoding='utf-8'))
        if state['revision'] == self.revision:
            with self.db:
                for ident in state['done']:
                    self._hide(ident)

    def mark_done(self, path, ident):
        if type(ident) is not int or not 0 < ident < 2**63:
            raise ValueError('Ungültige Befundnummer')
        if ident in self.done:
            return
        if not self.db.execute('SELECT 1 FROM findings WHERE rowid = ?', (ident,)).fetchone():
            raise ValueError('Unbekannter QA-Befund')
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            temporary = Path(directory) / path.name
            state = dict(revision=self.revision, done=sorted(self.done | {ident}))
            temporary.write_text(json.dumps(state), encoding='utf-8')
            temporary.replace(path)
        with self.db:
            self._hide(ident)

    def page(self, query):
        offset = min(2**63 - 1, max(0, int(query.get('offset', 0))))
        limit = min(200, max(1, int(query.get('limit', 50))))
        clauses, args = [], []
        for field in ('severity', 'source', 'code'):
            if query.get(field):
                clauses.append(field + ' = ?')
                args.append(query[field])
        for word in query.get('q', '').casefold().split()[:16]:
            clauses.append('instr(search, ?) > 0')
            args.append(word)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        with closing(self.db.cursor()) as cursor:
            total = cursor.execute('SELECT count(*) FROM findings' + where, args).fetchone()[0]
            rows = cursor.execute('SELECT rowid, data FROM findings' + where + ' ORDER BY rowid LIMIT ? OFFSET ?',
                                  [*args, limit, offset])
            return dict(revision=self.revision, codes=self.codes.copy(), total=total,
                        rows=[dict(json.loads(data), id=ident) for ident, data in rows])
