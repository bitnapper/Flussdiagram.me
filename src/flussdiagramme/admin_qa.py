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


def _save(path, state):
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)


def _fingerprint(row):
    # Display names may come from the manifest and change independently of the finding.
    content = {key: value for key, value in row.items() if key != 'name'}
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class QaIndex:
    """One private temporary database per report revision, guarded by AdminProject.lock."""

    def __init__(self, report_stamp=None):
        # Row numbers are stable only within the same streamed report.
        self.revision = sha256(repr(report_stamp).encode()).hexdigest()
        self.done = set()
        self.db = sqlite3.connect('', check_same_thread=False)
        self.close = weakref.finalize(self, self.db.close)
        self.codes = {}
        self.hidden = {}
        self.objects = {}
        self.db.execute('''CREATE TABLE findings (
            code TEXT, severity TEXT, source TEXT, search TEXT, data TEXT,
            fingerprint TEXT, hidden_key TEXT, done INTEGER DEFAULT 0, entry_id TEXT)''')

    def add(self, finding, source, river_id=None, name=None, entry_id=None):
        if not isinstance(finding, dict) or not finding.get('message'):
            return
        code = str(finding.get('code') or 'unknown')
        severity = str(finding.get('severity') or 'warning')
        ident = river_id or finding.get('wikidata_id')
        row = dict(code=code, severity=severity, source=source, identity=ident, name=name,
                   message=str(finding['message']), object_type=finding.get('object_type'),
                   osm_id=finding.get('osm_id'), details=finding.get('details'))
        self._insert(row, entry_id=entry_id)
        self.codes[code] = self.codes.get(code, 0) + 1

    def _insert(self, row, ident=None, hidden_key=None, entry_id=None):
        search = ' '.join(str(v) for v in row.values() if v is not None).casefold()
        self.db.execute('INSERT INTO findings (rowid,code,severity,source,search,data,fingerprint,hidden_key,entry_id) '
                        'VALUES (?,?,?,?,?,?,?,?,?)',
                        (ident, row['code'], row['severity'], row['source'], search,
                         json.dumps(row, ensure_ascii=False), _fingerprint(row), hidden_key, entry_id))

    def bind_objects(self, records):
        # Only the canonical build record contributes to map totals, even
        # when additional reports reference the same object.
        self.db.execute('CREATE INDEX by_entry ON findings (entry_id, severity, done, hidden_key)')
        for key, severity, count in self.db.execute(
                'SELECT entry_id, severity, count(*) FROM findings WHERE entry_id IS NOT NULL '
                'GROUP BY entry_id, severity'):
            record = records.get('object:' + key)
            if record:
                self.objects[key] = record
                record.setdefault('qa_counts', {})[severity] = count

    def _adjust(self, ident, delta):
        if not self.objects:
            return
        key, severity = self.db.execute('SELECT entry_id, severity FROM findings WHERE rowid = ?',
                                        (ident,)).fetchone()
        if key in self.objects:
            record = self.objects[key]
            counts = record['qa_counts'].copy()
            counts[severity] = counts.get(severity, 0) + delta
            if not counts[severity]:
                del counts[severity]
            record['qa_counts'] = counts

    def finish(self):
        for field in ('severity', 'source', 'fingerprint'):
            self.db.execute(f'CREATE INDEX by_{field} ON findings ({field})')
        self.db.execute('CREATE INDEX by_hidden_code ON findings (code) WHERE hidden_key IS NOT NULL')
        self.db.execute('CREATE INDEX by_open_code ON findings (code) WHERE hidden_key IS NULL AND done = 0')
        self.db.commit()
        self.codes = dict(sorted(self.codes.items()))

    def _mark_done(self, ident):
        row = self.db.execute('SELECT code FROM findings WHERE rowid = ? AND done = 0 AND hidden_key IS NULL',
                              (ident,)).fetchone()
        if row:
            self.db.execute('UPDATE findings SET done = 1 WHERE rowid = ?', (ident,))
            self.codes[row[0]] -= 1
            self.done.add(ident)
            self._adjust(ident, -1)

    def restore(self, path):
        hidden_path = path.with_name('qa-hidden.json')
        with self.db:
            if hidden_path.is_file():
                self.hidden = json.loads(hidden_path.read_text(encoding='utf-8'))
                for number, (key, entry) in enumerate(self.hidden.items(), 1):
                    fingerprint, ordinal = key.split(':')
                    row = self.db.execute('SELECT rowid, code FROM findings WHERE fingerprint = ? AND rowid > 0 '
                                          'ORDER BY rowid LIMIT 1 OFFSET ?', (fingerprint, int(ordinal))).fetchone()
                    if row:
                        self._set_hidden(row[0], row[1], key)
                    else:
                        # Keep a snapshot editable even when this build has no matching finding.
                        self._insert(entry['row'], -number, key)
            if path.is_file():
                state = json.loads(path.read_text(encoding='utf-8'))
                if state['revision'] == self.revision:
                    for ident in state['done']:
                        self._mark_done(ident)

    def _set_hidden(self, ident, code, key):
        self.db.execute('UPDATE findings SET hidden_key = ? WHERE rowid = ?', (key, ident))
        self.codes[code] -= 1
        self._adjust(ident, -1)

    def change(self, path, action, ident, note=''):
        hidden_path = path.with_name('qa-hidden.json')
        if action in ('unhide', 'note'):
            self._edit_hidden(hidden_path, action, ident, note)
            return
        if type(ident) is not int or not 0 < ident < 2**63:
            raise ValueError('Ungültige Befundnummer')
        if action == 'done' and ident in self.done:
            return
        row = self.db.execute('SELECT fingerprint, code, data FROM findings WHERE rowid = ? '
                              'AND hidden_key IS NULL AND done = 0', (ident,)).fetchone()
        if not row:
            raise ValueError('Unbekannter QA-Befund')
        if action == 'done':
            _save(path, dict(revision=self.revision, done=sorted(self.done | {ident})))
            with self.db:
                self._mark_done(ident)
        elif action == 'hide':
            fingerprint, code, data = row
            # Distinguish identical findings without depending on the order of other findings.
            ordinal = self.db.execute('SELECT count(*) FROM findings WHERE fingerprint = ? '
                                      'AND rowid > 0 AND rowid < ?', (fingerprint, ident)).fetchone()[0]
            key = f'{fingerprint}:{ordinal}'
            updated = {**self.hidden, key: dict(row=json.loads(data), note='')}
            _save(hidden_path, updated)
            self.hidden = updated
            with self.db:
                self._set_hidden(ident, code, key)
        else:
            raise ValueError('Unbekannte QA-Aktion')

    def _edit_hidden(self, hidden_path, action, ident, note):
        if not isinstance(ident, str) or ident not in self.hidden:
            raise ValueError('Unbekannte Ausblendung')
        updated = self.hidden.copy()
        if action == 'note':
            if not isinstance(note, str) or len(note) > 500:
                raise ValueError('Die Notiz darf höchstens 500 Zeichen enthalten.')
            updated[ident] = dict(updated[ident], note=note.strip())
        else:
            del updated[ident]
        _save(hidden_path, updated)
        self.hidden = updated
        if action == 'unhide':
            with self.db:
                rowid, code = self.db.execute('SELECT rowid, code FROM findings WHERE hidden_key = ?',
                                              (ident,)).fetchone()
                if rowid < 0:
                    self.db.execute('DELETE FROM findings WHERE rowid = ?', (rowid,))
                else:
                    self.db.execute('UPDATE findings SET hidden_key = NULL WHERE rowid = ?', (rowid,))
                    self.codes[code] += 1
                    self._adjust(rowid, 1)

    def page(self, query):
        offset = min(2**63 - 1, max(0, int(query.get('offset', 0))))
        limit = min(200, max(1, int(query.get('limit', 50))))
        hidden = query.get('view') == 'hidden'
        clauses = ['hidden_key IS NOT NULL' if hidden else 'hidden_key IS NULL AND done = 0']
        args = []
        for field in ('severity', 'source', 'code', 'entry_id'):
            if query.get(field):
                clauses.append(field + ' = ?')
                args.append(query[field])
        for word in query.get('q', '').casefold().split()[:16]:
            clauses.append('instr(search, ?) > 0')
            args.append(word)
        where = ' WHERE ' + ' AND '.join(clauses)
        with closing(self.db.cursor()) as cursor:
            total = cursor.execute('SELECT count(*) FROM findings' + where, args).fetchone()[0]
            codes = self.codes.copy()
            if query.get('entry_id'):
                visibility = 'hidden_key IS NOT NULL' if hidden else 'hidden_key IS NULL AND done = 0'
                codes = dict(cursor.execute('SELECT code, count(*) FROM findings WHERE entry_id = ? AND '
                                            + visibility + ' GROUP BY code ORDER BY code', (query['entry_id'],)))
            elif hidden:
                codes = dict(cursor.execute('SELECT code, count(*) FROM findings WHERE hidden_key IS NOT NULL '
                                            'GROUP BY code ORDER BY code'))
            order = 'code, rowid' if hidden else 'rowid'
            rows = cursor.execute('SELECT rowid, data, hidden_key, entry_id FROM findings' + where +
                                  ' ORDER BY ' + order + ' LIMIT ? OFFSET ?', [*args, limit, offset])
            result = []
            for ident, data, key, entry_id in rows:
                row = dict(json.loads(data), id=ident)
                if entry_id in self.objects:
                    record = self.objects[entry_id]
                    row.update(entry_id=entry_id, build_status=record['status'], mapped=bool(record['bbox']))
                if hidden:
                    row.update(id=key, present=ident > 0, note=self.hidden[key]['note'])
                result.append(row)
            return dict(revision=self.revision, codes=codes, total=total, rows=result)
