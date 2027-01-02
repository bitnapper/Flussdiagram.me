"""Stream the build report once and page its findings from a temporary index."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import stat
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


def _fingerprint(row):
    # Display names may come from the manifest and change independently of the finding.
    content = {key: value for key, value in row.items() if key != 'name'}
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _state_stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Keine reguläre Datei')
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Doppelter JSON-Schlüssel')
    return result


def _validate_done(state):
    if (not isinstance(state, dict) or not isinstance(state.get('revision'), str)
            or not re.fullmatch('[0-9a-f]{64}', state['revision'])
            or not isinstance(state.get('done'), list)
            or any(type(i) is not int or not 0 < i < 2**63 for i in state['done'])):
        raise ValueError('Ungültige Erledigt-Markierungen')


def _validate_hidden(state):
    if not isinstance(state, dict):
        raise ValueError('Liste der Ausblendungen ist ungültig')
    for key, entry in state.items():
        match = re.fullmatch(r'(group-)?([0-9a-f]{64}):(0|[1-9][0-9]{0,18})', key)
        if not match or int(match[3]) >= 2**63:
            raise ValueError('Ungültige Kennung einer Ausblendung')
        if not isinstance(entry, dict) or not isinstance(entry.get('note'), str) or len(entry['note']) > 500:
            raise ValueError('Fehlende oder ungültige Notiz')
        row = entry.get('row')
        if (not isinstance(row, dict)
                or not all(isinstance(row.get(k), str) and row[k] for k in ('code', 'severity', 'source', 'message'))
                or not all(k in row and (row[k] is None or isinstance(row[k], str)) for k in ('identity', 'name'))):
            raise ValueError('Unvollständiger QA-Befund')
        # Escaped lone surrogates and non-finite numbers cannot be served as UTF-8 JSON.
        json.dumps(entry, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if _fingerprint(dict(row, identity=None) if match[1] else row) != match[2]:
            raise ValueError('QA-Befund passt nicht zur gespeicherten Kennung')


class QaIndex:
    """One private temporary database per report revision, guarded by AdminProject.lock."""

    def __init__(self, report_stamp=None):
        # Row numbers are stable only within the same streamed report.
        self.revision = sha256(repr(report_stamp).encode()).hexdigest()
        self.valid = True
        self.done = set()
        self.db = sqlite3.connect('', check_same_thread=False)
        self.close = weakref.finalize(self, self.db.close)
        self.codes = None
        self.hidden = {}
        self.state_errors = {}
        self._state_stamps = {}
        self.objects = {}
        self._pending_counts = None
        self.db.execute('''CREATE TABLE findings (
            code TEXT, severity TEXT, source TEXT, search TEXT, data TEXT,
            fingerprint TEXT, hidden_key TEXT, done INTEGER DEFAULT 0, entry_id TEXT,
            group_key TEXT, leader INTEGER)''')
        self.db.execute('CREATE INDEX by_group_key ON findings(group_key) WHERE group_key IS NOT NULL')
        self.db.execute('CREATE INDEX by_fingerprint ON findings(fingerprint)')

    def add(self, finding, source, river_id=None, name=None, entry_id=None):
        if not isinstance(finding, dict) or not finding.get('message'):
            return
        code = str(finding.get('code') or 'unknown')
        severity = str(finding.get('severity') or 'warning')
        ident = river_id or finding.get('wikidata_id')
        row = dict(code=code, severity=severity, source=source, identity=ident, name=name,
                   message=str(finding['message']), object_type=finding.get('object_type'),
                   osm_id=finding.get('osm_id'), details=finding.get('details'))
        # Group only findings with an explicit, unambiguous OSM reference.
        # Keep each original row for map counts, search and pre-existing decisions.
        group_key = None
        if (source == 'model' and entry_id and entry_id == ident and row['object_type'] in ('way', 'node', 'relation')
                and type(row['osm_id']) is int and row['osm_id'] > 0):
            group_key = 'group-' + _fingerprint(dict(row, identity=None))
        self._insert(row, entry_id=entry_id, group_key=group_key)

    def _insert(self, row, ident=None, hidden_key=None, entry_id=None, group_key=None):
        search = ' '.join(str(v) for v in row.values() if v is not None).casefold()
        fingerprint = _fingerprint(row)
        leader = True
        if group_key:
            # Repeated occurrences within a single river remain individually actionable.
            ordinal = self.db.execute('SELECT count(*) FROM findings WHERE fingerprint = ?',
                                      (fingerprint,)).fetchone()[0]
            group_key += f':{ordinal}'
            first = self.db.execute('SELECT rowid FROM findings WHERE group_key = ? LIMIT 1',
                                    (group_key,)).fetchone()
            leader = first is None
        self.db.execute('INSERT INTO findings (rowid,code,severity,source,search,data,fingerprint,hidden_key,'
                        'entry_id,group_key,leader) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                        (ident, row['code'], row['severity'], row['source'], search,
                         json.dumps(row, ensure_ascii=False), fingerprint, hidden_key, entry_id, group_key, leader))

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
            if self._pending_counts is None:
                counts = record['qa_counts']
            else:
                counts = self._pending_counts.setdefault(key, record['qa_counts'].copy())
            counts[severity] = counts.get(severity, 0) + delta
            if not counts[severity]:
                del counts[severity]

    def finish(self):
        for field in ('severity', 'source'):
            self.db.execute(f'CREATE INDEX by_{field} ON findings ({field})')
        self.db.execute('CREATE INDEX by_hidden ON findings (hidden_key) WHERE hidden_key IS NOT NULL')
        self.db.execute('CREATE INDEX by_open_code ON findings (code) '
                        'WHERE hidden_key IS NULL AND done = 0 AND leader = 1')
        self.db.commit()

    def _refresh_leader(self, ident):
        # Older decisions can affect just one member, including the first one.
        key = self.db.execute('SELECT group_key FROM findings WHERE rowid = ?', (ident,)).fetchone()
        if key and key[0]:
            self.db.execute('UPDATE findings SET leader = (rowid = (SELECT min(rowid) FROM findings '
                            'WHERE group_key = ? AND hidden_key IS NULL AND done = 0)) WHERE group_key = ?',
                            (key[0], key[0]))

    def _mark_done(self, ident):
        row = self.db.execute('SELECT code FROM findings WHERE rowid = ? AND done = 0 AND hidden_key IS NULL',
                              (ident,)).fetchone()
        if row:
            self.db.execute('UPDATE findings SET done = 1 WHERE rowid = ?', (ident,))
            self.codes = None
            self._adjust(ident, -1)
        return bool(row)

    def _load_state(self, path, kind, validate):
        try:
            stamp = _state_stamp(path)
            self._state_stamps[path] = stamp
            if stamp is None:
                return None
            state = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_fields)
            validate(state)
            return state
        except (OSError, ValueError, RecursionError) as exc:
            actions = 'Erledigen' if kind == 'done' else 'Ausblenden, Wiedereinblenden und Notizen'
            self.state_errors[kind] = (f'{path.name} konnte nicht geladen werden ({exc}). '
                                       f'{actions} gesperrt. Datei prüfen und Konsole neu starten.')
            return None

    def restore(self, path):
        hidden_path = path.with_name('qa-hidden.json')
        self.hidden = self._load_state(hidden_path, 'hidden', _validate_hidden) or {}
        state = self._load_state(path, 'done', _validate_done)
        with self.db:
            if self.hidden:
                # Restore legacy per-river notes before applying wider group decisions.
                entries = sorted(self.hidden.items(), key=lambda item: item[0].startswith('group-'))
                for number, (key, entry) in enumerate(entries, 1):
                    if key.startswith('group-'):
                        matches = self.db.execute('SELECT rowid FROM findings WHERE group_key = ? '
                                                  'AND hidden_key IS NULL', (key,)).fetchall()
                    else:
                        # Old keys refer to one occurrence in one river.
                        fingerprint, ordinal = key.split(':')
                        matches = self.db.execute('SELECT rowid FROM findings WHERE fingerprint = ? AND rowid > 0 '
                                                  'ORDER BY rowid LIMIT 1 OFFSET ?', (fingerprint, int(ordinal))).fetchall()
                    if matches:
                        for (rowid,) in matches:
                            self._set_hidden(rowid, key)
                        if not key.startswith('group-'):
                            self._refresh_leader(matches[0][0])
                    else:
                        # Keep a snapshot editable even when this build has no matching finding.
                        self._insert(entry['row'], -number, key)
            if state and state['revision'] == self.revision:
                for ident in state['done']:
                    if self._mark_done(ident):
                        self.done.add(ident)
                    self._refresh_leader(ident)

    def _set_hidden(self, ident, key):
        self.db.execute('UPDATE findings SET hidden_key = ? WHERE rowid = ?', (key, ident))
        self.codes = None
        self._adjust(ident, -1)

    @contextmanager
    def _decision(self, path, state):
        # The JSON file is authoritative. Prepare it before touching the index,
        # then publish it only once all group members have committed.
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            temporary = Path(directory) / path.name
            temporary.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
            # Map readers may still hold references to these records. Only
            # publish their new counts after both writes have succeeded.
            self.valid = False
            self._pending_counts = {}
            try:
                with self.db:
                    yield
                if _state_stamp(path) != self._state_stamps[path]:
                    raise ValueError(f'{path.name} wurde zwischenzeitlich geändert. Befunde neu laden.')
                stamp = _state_stamp(temporary)
                temporary.replace(path)
                self._state_stamps[path] = stamp
                for key, counts in self._pending_counts.items():
                    self.objects[key]['qa_counts'] = counts
            finally:
                self._pending_counts = None
        # A failed commit or rename leaves the index invalid. AdminProject
        # reconstructs it from the saved decisions before the next request.
        self.valid = True

    def change(self, path, action, ident, note=''):
        hidden_path = path.with_name('qa-hidden.json')
        kind = 'done' if action == 'done' else 'hidden'
        if kind in self.state_errors:
            raise ValueError(self.state_errors[kind])
        if action in ('unhide', 'note'):
            self._edit_hidden(hidden_path, action, ident, note)
            return
        if type(ident) is not int or not 0 < ident < 2**63:
            raise ValueError('Ungültige Befundnummer')
        if action == 'done' and ident in self.done:
            return
        row = self.db.execute('SELECT fingerprint, group_key, data FROM findings WHERE rowid = ? '
                              'AND hidden_key IS NULL AND done = 0', (ident,)).fetchone()
        if not row:
            raise ValueError('Unbekannter QA-Befund')
        fingerprint, key, data = row
        members = [ident]
        if key:
            members = [r[0] for r in self.db.execute(
                'SELECT rowid FROM findings WHERE group_key = ? AND hidden_key IS NULL AND done = 0', (key,))]
        if action == 'done':
            updated = dict(revision=self.revision, done=sorted(self.done.union(members)))
            with self._decision(path, updated):
                for member in members:
                    self._mark_done(member)
            self.done.update(members)
        elif action == 'hide':
            if len(members) == 1:
                # A single-row action must not silence another river in a later build.
                ordinal = self.db.execute('SELECT count(*) FROM findings WHERE fingerprint = ? '
                                          'AND rowid > 0 AND rowid < ?', (fingerprint, ident)).fetchone()[0]
                key = f'{fingerprint}:{ordinal}'
            updated = {**self.hidden, key: dict(row=json.loads(data), note='')}
            with self._decision(hidden_path, updated):
                for member in members:
                    self._set_hidden(member, key)
            self.hidden = updated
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
        with self._decision(hidden_path, updated):
            if action == 'unhide':
                matches = self.db.execute('SELECT rowid, group_key FROM findings WHERE hidden_key = ?',
                                          (ident,)).fetchall()
                for rowid, group_key in matches:
                    if rowid < 0:
                        self.db.execute('DELETE FROM findings WHERE rowid = ?', (rowid,))
                    elif group_key in updated:
                        # Removing an older individual note leaves the group decision in force.
                        self.db.execute('DELETE FROM findings WHERE rowid < 0 AND hidden_key = ?', (group_key,))
                        self.db.execute('UPDATE findings SET hidden_key = ? WHERE rowid = ?', (group_key, rowid))
                    else:
                        self.db.execute('UPDATE findings SET hidden_key = NULL WHERE rowid = ?', (rowid,))
                        self.codes = None
                        self._adjust(rowid, 1)
                if matches:
                    self._refresh_leader(matches[0][0])
        self.hidden = updated

    def _river(self, data, entry_id):
        river = {field: data[field] for field in ('identity', 'name')}
        if entry_id in self.objects:
            record = self.objects[entry_id]
            river.update(entry_id=entry_id, build_status=record['status'], mapped=bool(record['bbox']))
        return river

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
        # Normal pages use the indexed first occurrence. A name search may
        # match only a later river, so choose a representative after filtering.
        visibility = clauses[0]
        group = None
        if hidden:
            group = 'hidden_key'
        elif not query.get('entry_id'):
            if query.get('q', '').strip():
                group = 'coalesce(group_key, rowid)'
            else:
                clauses.append('leader = 1')
        where = ' WHERE ' + ' AND '.join(clauses)
        if group:
            where = ' WHERE rowid IN (SELECT min(rowid) FROM findings' + where + ' GROUP BY ' + group + ')'
        with closing(self.db.cursor()) as cursor:
            total = cursor.execute('SELECT count(*) FROM findings' + where, args).fetchone()[0]
            if query.get('entry_id'):
                codes = dict(cursor.execute('SELECT code, count(*) FROM findings WHERE entry_id = ? AND '
                                            + visibility + ' GROUP BY code ORDER BY code', (query['entry_id'],)))
            elif hidden:
                codes = dict(cursor.execute('SELECT code, count(DISTINCT hidden_key) FROM findings '
                                            'WHERE hidden_key IS NOT NULL GROUP BY code ORDER BY code'))
            else:
                if self.codes is None:
                    self.codes = dict(cursor.execute('SELECT code, count(*) FROM findings WHERE '
                                                     + visibility + ' AND leader = 1 GROUP BY code ORDER BY code'))
                codes = self.codes.copy()
            order = 'code, rowid' if hidden else 'rowid'
            rows = cursor.execute('SELECT rowid, data, hidden_key, entry_id, group_key FROM findings' + where +
                                  ' ORDER BY ' + order + ' LIMIT ? OFFSET ?', [*args, limit, offset])
            result = []
            for ident, data, key, entry_id, group_key in rows:
                row = dict(json.loads(data), id=ident)
                row.update(self._river(row, entry_id))
                if group_key:
                    members = self.db.execute('SELECT data, entry_id FROM findings WHERE group_key = ? AND '
                                              + ('hidden_key = ?' if hidden else visibility) + ' ORDER BY rowid',
                                              (group_key, key) if hidden else (group_key,))
                    rivers = [self._river(json.loads(d), e) for d, e in members]
                    if len(rivers) > 1:
                        row['rivers'] = rivers
                if hidden:
                    row.update(id=key, present=ident > 0, note=self.hidden[key]['note'])
                result.append(row)
            return dict(revision=self.revision, codes=codes, total=total, rows=result, state_errors=self.state_errors)
