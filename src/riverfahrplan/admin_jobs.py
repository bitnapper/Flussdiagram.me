"""Bounded local jobs; outputs are staged outside the published build."""
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid

from .admin_reports import identity, safe_file


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def build_read_lock(root):
    key = sha256(str(root).encode()).hexdigest()
    with ExitStack() as stack:
        for path in (root.parent / f'.native-run-{key}.lock', root / '.native-build.lock'):
            if path.is_symlink():
                raise ValueError('Build-Sperre darf kein Symlink sein')
            if path.exists():
                lock = stack.enter_context(path.open('rb'))
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError('Der Build wird gerade verändert. Auftrag später erneut starten.') from None
        yield


class JobManager:
    def __init__(self, project, directory=None, rust_command=None):
        self.project = project
        self.rust_command = str(Path(rust_command).resolve(strict=True)) if rust_command else None
        self.directory = Path(directory or project.root.parent / (project.root.name + '-admin')).resolve()
        if self.directory.is_relative_to(project.root):
            raise ValueError('Auftragsverzeichnis muss außerhalb des Builds liegen')
        self.directory.mkdir(parents=True, exist_ok=True)
        lock_path = self.directory / '.console.lock'
        if lock_path.is_symlink():
            raise ValueError('Unsicheres Auftragsverzeichnis')
        self.file_lock = lock_path.open('a+b')
        try:
            fcntl.flock(self.file_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.file_lock.close()
            raise ValueError('Dieses Auftragsverzeichnis wird bereits verwendet') from None
        self.condition = threading.Condition(threading.RLock())
        self.process = None
        self.current = None
        self.stopping = False
        self.jobs = {}
        state = self.directory / 'jobs.json'
        try:
            if state.exists():
                data = json.loads(state.read_text())
                if (data.get('schema_version') != 1 or data.get('build') != str(project.root)
                        or not isinstance(data.get('jobs'), list)):
                    raise ValueError('Ungültiger Auftragsbestand')
                for job in data['jobs']:
                    if not isinstance(job, dict) or not self.valid_id(job.get('id')):
                        raise ValueError('Ungültige Auftragskennung')
                    if job['status'] in {'queued', 'running'}:
                        job.update(status='interrupted', finished=now(), error='Konsole wurde vor Auftragsende beendet; nicht automatisch neu gestartet.')
                    self.jobs[job['id']] = job
                    if job['status'] == 'completed':
                        self._reports(job)
            self._save()
        except Exception:
            self.file_lock.close()
            raise
        self.thread = threading.Thread(target=self._worker, name='riverfahrplan-admin-jobs', daemon=True)
        self.thread.start()

    @staticmethod
    def valid_id(value):
        return isinstance(value, str) and len(value) == 32 and all(c in '0123456789abcdef' for c in value)

    def _save(self):
        content = json.dumps({'schema_version': 1, 'build': str(self.project.root), 'jobs': list(self.jobs.values())}, ensure_ascii=False)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.directory, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, self.directory / 'jobs.json')

    def validate(self, action, ident, options):
        self.project.reload()
        if action not in {'svg', 'tributaries', 'gkz'}:
            raise ValueError('Unbekannte Aktion')
        if set(options) - {'layout', 'scale', 'recursive'}:
            raise ValueError('Unbekannte Auftragsoption')
        if options.get('layout', 'metro') not in {'metro', 'compact', 'wide'} or options.get('scale', 'uniform') not in {'uniform', 'proportional'}:
            raise ValueError('Ungültige Darstellung')
        if type(options.get('recursive', False)) is not bool:
            raise ValueError('Ungültige Rekursionsoption')
        if action != 'gkz':
            if identity(ident) is None:
                raise ValueError('Gültige Gewässerkennung erforderlich')
            self.project.artifact(ident, 'river_json')
            if action == 'svg' and self.project.entries[ident].get('entity_kind') == 'waterbody':
                raise ValueError('Diese SVG-Vorschau unterstützt zunächst Fließgewässer')
            if action == 'tributaries' and not ident.startswith('Q'):
                raise ValueError('Wikidata-Export benötigt eine Q-Kennung')
        elif ident is not None:
            raise ValueError('Der GKZ-Export prüft den gesamten Build')

    def submit(self, action, ident=None, options=None):
        options = options or {}
        if not isinstance(options, dict):
            raise ValueError('Ungültige Optionen')
        self.validate(action, ident, options)
        with self.condition:
            if self.stopping or sum(j['status'] in {'queued', 'running'} for j in self.jobs.values()) >= 20:
                raise ValueError('Die Auftragswarteschlange ist voll oder wird beendet')
            job = dict(id=uuid.uuid4().hex, action=action, identity=ident, options=options,
                       status='queued', created=now(), error=None, returncode=None)
            (self.directory / job['id']).mkdir(mode=0o700)
            self.jobs[job['id']] = job
            self._save()
            self.condition.notify()
            return dict(job)

    def command(self, job):
        directory = self.directory / job['id']
        action, ident, options = job['action'], job['identity'], job['options']
        self.validate(action, ident, options)
        if action == 'svg':
            source = self.project.artifact(ident, 'river_json')
            shutil.copyfile(source, directory / 'model.json')
            command = [sys.executable, '-m', 'riverfahrplan.cli', '--river-json-input', str(directory / 'model.json'),
                       '--svg-output', str(directory / 'preview.svg'), '--layout-preset', options.get('layout', 'metro'),
                       '--vertical-scale', options.get('scale', 'uniform'), '--waterway-link-mode', 'none']
            if self.rust_command:
                command += ['--rust-command', self.rust_command]
        elif action == 'tributaries':
            command = [sys.executable, '-m', 'riverfahrplan.wikidata_tributaries', ident,
                       '--dist', str(self.project.site), '--quickstatements', str(directory / 'statements.qs'),
                       '--review', str(directory / 'review.md'), '--review-json', str(directory / 'review.json'), '--maxlag', '5']
            if options.get('recursive'):
                command.append('--recursive')
        else:
            command = [sys.executable, '-m', 'riverfahrplan.wikidata_gkz', '--output', str(self.project.root),
                       '--review', str(directory / 'review.csv'), '--quickstatements', str(directory / 'statements.qs'), '--maxlag', '5']
        return command

    def _reports(self, job):
        directory = self.directory / job['id']
        for name in ('review.csv', 'review.json', 'review.relations.csv'):
            try:
                path = safe_file(directory, name)
            except ValueError:
                continue
            self.project.add_report(path)

    def _worker(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.stopping or any(j['status'] == 'queued' for j in self.jobs.values()))
                if self.stopping:
                    return
                job = next(j for j in self.jobs.values() if j['status'] == 'queued')
                job.update(status='running', started=now())
                self.current = job['id']
                self._save()
            try:
                with build_read_lock(self.project.root):
                    command = self.command(job)
                    with (self.directory / job['id'] / 'output.log').open('wb') as log:
                        with self.condition:
                            if job.get('cancel_requested'):
                                raise ValueError('Auftrag abgebrochen')
                            self.process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
                        code = self.process.wait()
                    with self.condition:
                        job.update(returncode=code, status='cancelled' if job.get('cancel_requested') else 'completed' if code == 0 else 'failed')
                        if code and not job.get('cancel_requested'):
                            job['error'] = f'Programm beendet mit Status {code}; siehe Protokoll.'
                    if job['status'] == 'completed':
                        self._reports(job)
            except Exception as exc:
                with self.condition:
                    job.update(status='cancelled' if job.get('cancel_requested') else 'failed', error=str(exc))
            finally:
                with self.condition:
                    self.process, self.current = None, None
                    job['finished'] = now()
                    self._save()
                    self.condition.notify_all()

    def cancel(self, job_id):
        with self.condition:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValueError('Auftrag nicht gefunden')
            if job['status'] not in {'queued', 'running'}:
                return
            job['cancel_requested'] = True
            if job['status'] == 'queued':
                job.update(status='cancelled', finished=now())
            process = self.process if self.current == job_id else None
            self._save()
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            except ProcessLookupError:
                pass

    def listing(self):
        with self.condition:
            result = []
            for job in reversed(list(self.jobs.values())):
                item = dict(job)
                directory = self.directory / job['id']
                item['files'] = []
                for path in sorted(directory.iterdir()) if directory.is_dir() and job['status'] == 'completed' else []:
                    if path.name != 'model.json' and path.suffix in {'.svg', '.csv', '.json', '.md', '.qs'}:
                        try:
                            safe_file(directory, path.name)
                            item['files'].append(path.name)
                        except ValueError:
                            pass
                result.append(item)
            return result

    def file(self, job_id, name):
        with self.condition:
            if job_id not in self.jobs or name == 'model.json' or Path(name).name != name:
                raise ValueError('Datei nicht gefunden')
            if name != 'output.log' and self.jobs[job_id]['status'] != 'completed':
                raise ValueError('Ergebnis ist erst nach erfolgreichem Abschluss verfügbar')
            if name != 'output.log' and Path(name).suffix not in {'.svg', '.csv', '.json', '.md', '.qs'}:
                raise ValueError('Dateityp nicht freigegeben')
            return safe_file(self.directory / job_id, name)

    def close(self):
        with self.condition:
            self.stopping = True
            active = [j['id'] for j in self.jobs.values() if j['status'] in {'queued', 'running'}]
            self.condition.notify_all()
        for job_id in active:
            self.cancel(job_id)
        self.thread.join(timeout=5)
        self.file_lock.close()
