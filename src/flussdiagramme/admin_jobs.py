"""Bounded local jobs; outputs are staged outside the published build."""
from contextlib import contextmanager, ExitStack, nullcontext
from datetime import datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import shlex
import signal
import stat
import re
import subprocess
import sys
import tempfile
import threading
import time

from .detail_io import read_json, unique_fields
from .build_locks import build_lock_paths
from .admin_reports import identity, report_source, safe_file


ACTIONS = {'svg', 'tributaries', 'gkz', 'rebuild', 'publish', 'publish_svg', 'pbf_update', 'build', 'upload'}
STATUSES = {'queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted'}
EXPORT_REVIEWS = {'tributaries': ('review.json',), 'gkz': ('review.csv', 'review.relations.csv')}


class JobHistoryConflict(OSError):
    """The saved job history no longer matches the console snapshot."""


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def build_read_lock(root):
    with ExitStack() as stack:
        for path in build_lock_paths(root, create=False):
            if path.is_symlink():
                raise ValueError('Build-Sperre darf kein Symlink sein')
            if path.exists():
                lock = stack.enter_context(path.open('rb'))
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError('Der Build wird gerade verändert. Auftrag später erneut starten.') from None
        yield


@contextmanager
def pbf_update_lock(root):
    """Serialize builds/updates from consoles sharing PBF files."""
    path = root / 'var/pbf'
    path.mkdir(parents=True, exist_ok=True)
    fd = os.open(path / '.admin-update.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, 'a+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Build oder PBF-Update läuft bereits in einer anderen Konsole') from None
        yield


class JobManager:
    def __init__(self, project, directory=None, rust_command=None, *, pbf_inputs=(), runtime_config=None,
                 osmium_command='osmium', native_cache_mib='auto', config=None, project_root=None):
        self.project = project
        self.config = config
        self.project_root = Path(project_root).resolve(strict=True) if project_root else None
        if self.project_root and (self.project_root / 'var/pbf').resolve().is_relative_to(project.root):
            raise ValueError('PBF-Verzeichnis muss außerhalb des Builds liegen')
        self.pbf_inputs = [str(Path(p).resolve(strict=True)) for p in pbf_inputs]
        self.runtime_config = str(Path(runtime_config).resolve(strict=True)) if runtime_config else None
        from .native_memory import parse_budget
        try:
            self.native_cache_mib = str(parse_budget(native_cache_mib))
        except Exception as exc:
            raise ValueError('Speicherbudget muss auto oder eine positive MiB-Zahl sein') from exc
        self.osmium_command = osmium_command
        self.rust_command = str(Path(rust_command).resolve(strict=True)) if rust_command else None
        if self.runtime_config and self.pbf_inputs and not self.rust_command:
            from .cli import resolve_rust_command
            self.rust_command = str(resolve_rust_command())
        from .admin_rebuild import build_lock, journal_path, recover
        if journal_path(project.root).exists():
            with build_lock(project.root, exclusive=True):
                recover(project.root)
            project.stamp = None
            project.reload()
        default_directory = project.root.parent / 'var' / 'tmp' / 'admin' / project.root.name
        self.directory = Path(directory or default_directory).resolve()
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
        self.retention_days = 6
        self.cleanup_error = None
        self.persistence_error = None
        self.next_cleanup = 0
        self._history_digest = None
        self._history_stamp = None
        state = self.directory / 'jobs.json'
        try:
            if warning := self.recovery_warning:
                print(warning, file=sys.stderr)
            data = self._read_history(state)
            if data is not None:
                self.retention_days = data.get('retention_days', 6)
                for job in data['jobs']:
                    if job['status'] in {'queued', 'running'}:
                        job.update(status='interrupted', finished=now(), error='Konsole wurde vor Auftragsende beendet; nicht automatisch neu gestartet.')
                    self.jobs[job['id']] = job
                    if job['status'] == 'completed' and job['action'] not in EXPORT_REVIEWS:
                        self._reports(job)
                self._refresh_export_reports()
                if any(job['action'] == 'publish' for job in self.jobs.values()):
                    project.reload()
                updates = project.publications
                for job in self.jobs.values():
                    if job['action'] != 'publish':
                        continue
                    source_id = job.get('options', {}).get('source_job')
                    source = self.jobs.get(source_id)
                    applied = updates.get(source_id)
                    if source and applied:
                        job.update(status='completed', error=None, finished=job.get('finished') or applied)
                        source['published'] = applied
                    elif source and job['status'] == 'completed':
                        source['published'] = source.get('published') or job.get('finished') or now()
            for job in self.jobs.values():
                if job['action'] == 'publish_svg' and self._svg_receipt(job):
                    job.update(status='completed', error=None)
            self._add_job_names(self.jobs.values())
            project.set_qa_state(self.directory / 'qa-done.json')
            self._save()
            self.cleanup(force=True)
        except Exception:
            self.file_lock.close()
            raise
        self.thread = threading.Thread(target=self._worker, name='flussdiagramme-admin-jobs', daemon=True)
        self.thread.start()

    def _read_history(self, path):
        """Check the complete snapshot before registering reports or recovering jobs."""
        try:
            try:
                info = path.lstat()
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('Keine reguläre Datei')
            raw = path.read_bytes()
            self._history_digest = sha256(raw).digest()
            data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_fields)
            if not isinstance(data, dict):
                raise ValueError('JSON-Objekt erwartet')
            if type(data.get('schema_version')) is not int or data['schema_version'] != 1:
                raise ValueError('Fehlende oder unbekannte schema_version (erwartet 1)')
            if data.get('build') != str(self.project.root):
                raise ValueError(f"Gespeicherter Build {data.get('build')!r} passt nicht zum gewählten Build {self.project.root}")
            if not isinstance(data.get('jobs'), list):
                raise ValueError('Auftragsliste jobs fehlt oder ist ungültig')
            self.validate_retention(data.get('retention_days', 6))
            seen = {}
            for number, job in enumerate(data['jobs'], 1):
                try:
                    self._validate_saved_job(job)
                    if job['id'] in seen:
                        raise ValueError(f"Doppelte Kennung {job['id']}")
                    seen[job['id']] = job
                except ValueError as exc:
                    raise ValueError(f'Auftrag {number}: {exc}') from exc
            for number, job in enumerate(data['jobs'], 1):
                if job['action'] not in {'publish', 'publish_svg'}:
                    continue
                source = seen.get(job['options']['source_job'])
                expected = 'svg' if job['action'] == 'publish_svg' else 'rebuild'
                if source and (source['action'] != expected or source['status'] != 'completed'
                               or source['identity'] != job['identity']):
                    raise ValueError(f'Auftrag {number}: Vorschau (source_job) passt nicht zur Übernahme')
            return data
        except UnicodeDecodeError as exc:
            raise ValueError(f'{path}: Ungültiges UTF-8 bei Byte {exc.start}') from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f'{path}: Ungültiges JSON in Zeile {exc.lineno}, Spalte {exc.colno}') from exc
        except (ValueError, RecursionError) as exc:
            raise ValueError(f'{path}: Ungültiger Auftragsbestand: {exc}') from exc

    @classmethod
    def _validate_saved_job(cls, job):
        # History can outlive its inputs, tools and source jobs. Never run the
        # submission preflight or require files that retention may have removed.
        if not isinstance(job, dict):
            raise ValueError('JSON-Objekt erwartet')
        if not cls.valid_id(job.get('id')):
            raise ValueError('Ungültige Kennung')
        if not isinstance(job.get('action'), str) or job['action'] not in ACTIONS:
            raise ValueError('Fehlende oder unbekannte Aktion (action)')
        if not isinstance(job.get('status'), str) or job['status'] not in STATUSES:
            raise ValueError('Fehlender oder unbekannter Auftragsstatus (status)')
        ident = job.get('identity')
        if job['action'] in {'svg', 'rebuild', 'publish', 'publish_svg', 'tributaries'}:
            if not isinstance(ident, str) or not identity(ident.removeprefix('waterbody:')):
                raise ValueError('Ungültige Gewässerkennung (identity)')
            if job['action'] == 'tributaries' and not ident.startswith('Q'):
                raise ValueError('Wikidata-Export benötigt eine Q-Kennung (identity)')
        elif ident is not None:
            raise ValueError('Unerwartete Gewässerkennung (identity)')
        options = job.get('options', {})
        if not isinstance(options, dict):
            raise ValueError('Ungültige Auftragsoptionen (options)')
        if job['action'] == 'build' and options.get('mode') not in ('full', 'incremental'):
            raise ValueError('Ungültiger Build-Modus (options.mode)')
        if job['action'] == 'upload' and type(options.get('dry_run')) is not bool:
            raise ValueError('Fehlende oder ungültige Testlaufangabe (options.dry_run)')
        if job['action'] in {'publish', 'publish_svg'} or 'source_job' in options:
            if not cls.valid_id(options.get('source_job')) or options['source_job'] == job['id']:
                raise ValueError('Ungültiger Vorschauverweis (source_job)')
        for field in ('created', 'started', 'finished', 'published', 'qs_added', 'water_name'):
            if field in job and not isinstance(job[field], str):
                raise ValueError(f'Ungültiges Feld {field}')
        if job.get('returncode') is not None and type(job['returncode']) is not int:
            raise ValueError('Ungültiger returncode')
        if job.get('error') is not None and not isinstance(job['error'], str):
            raise ValueError('Ungültiges Fehlerfeld (error)')
        if 'cancel_requested' in job and type(job['cancel_requested']) is not bool:
            raise ValueError('Ungültiges Feld cancel_requested')
        if 'regions' in job and (not isinstance(job['regions'], list)
                                 or not all(isinstance(region, str) for region in job['regions'])):
            raise ValueError('Ungültige Regionsliste (regions)')
        if 'build_settings' in job and not isinstance(job['build_settings'], dict):
            raise ValueError('Ungültige Build-Einstellungen (build_settings)')
        # Escaped lone surrogates and non-finite numbers break the UTF-8 JSON API.
        try:
            json.dumps(job, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except ValueError as exc:
            raise ValueError('Ungültiger UTF-8- oder JSON-Wert') from exc

    def _add_job_names(self, jobs):
        # Resolve older jobs once, not on every poll. Failed builds may only
        # have a report record and no published manifest entry.
        missing = [j for j in jobs if j.get('identity') and not j.get('water_name')]
        names = {j['identity']: self.project.entries.get(j['identity'], {}).get('name') for j in missing}
        if any(not name for name in names.values()):
            for row in self.project.rows:
                key = row['entry_id']
                if key in names and not names[key] and row['key'] == 'object:' + key:
                    names[key] = row['name']
        for job in missing:
            name = names[job['identity']]
            if name and name != job['identity'].removeprefix('waterbody:'):
                job['water_name'] = name

    @staticmethod
    def valid_id(value):
        if not isinstance(value, str):
            return False
        if re.fullmatch(r'[0-9a-f]{32}', value):
            return True  # Existing job folders and saved source references remain valid.
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z', value):
            return False
        try:
            datetime.fromisoformat(value.replace('Z', '+00:00'))
            return True
        except ValueError:
            return False

    def new_id(self):
        stamp = datetime.now(timezone.utc)
        while True:
            ident = stamp.isoformat(timespec='microseconds').replace('+00:00', 'Z')
            path = self.directory / ident
            if ident not in self.jobs and not path.exists() and not path.is_symlink():
                return ident
            stamp += timedelta(microseconds=1)

    @staticmethod
    def validate_retention(days):
        if type(days) is not int or not 1 <= days <= 3650:
            raise ValueError('Aufbewahrungszeit muss zwischen 1 und 3650 ganzen Tagen liegen')
        return days

    def settings(self):
        with self.condition:
            return dict(retention_days=self.retention_days, directory=str(self.directory),
                        cleanup_error=self.cleanup_error, recovery_warning=self.recovery_warning)

    def save_settings(self, days):
        days = self.validate_retention(days)
        with self.condition:
            previous, self.retention_days = self.retention_days, days
            try:
                self._save()
            except OSError:
                self.retention_days = previous
                raise
            self.cleanup(force=True)
            self.condition.notify_all()
            return self.settings()

    def cleanup(self, *, force=False):
        """Expire finished jobs only; keep active jobs and their source chain."""
        with self.condition:
            if not force and time.monotonic() < self.next_cleanup:
                return
            if self._history_warning(verify=True):
                return
            self.next_cleanup = time.monotonic() + 3600
            # A recovery snapshot can describe a different retention policy.
            # Protect all results until every snapshot has been reviewed and moved.
            if self.recovery_warning:
                return
            protected = {ident for ident, job in self.jobs.items() if job['status'] in {'queued', 'running'}}
            protected.update(ident for ident, job in self.jobs.items() if job.get('qs_added'))
            if self.current:
                protected.add(self.current)
            pending = list(protected)
            while pending:
                source = self.jobs.get(pending.pop(), {}).get('options', {}).get('source_job')
                if source in self.jobs and source not in protected:
                    protected.add(source)
                    pending.append(source)
            cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
            removed, errors = [], []
            for ident, job in list(self.jobs.items()):
                if ident in protected or not self.valid_id(ident):
                    continue
                directory = self.directory / ident
                if directory.is_symlink():
                    errors.append(f'{ident}: Auftragsordner ist ein Symlink')
                    continue
                if directory.exists():
                    try:
                        value = job.get('finished') or job['created']
                        if not isinstance(value, str):
                            continue
                        finished = datetime.fromisoformat(value.replace('Z', '+00:00'))
                        if finished.tzinfo is None or finished >= cutoff:
                            continue
                    except (ValueError, KeyError, TypeError):
                        continue
                    if self._history_warning():
                        break
                    try:
                        shutil.rmtree(directory)
                    except OSError as exc:
                        errors.append(f'{ident}: {exc}')
                        continue
                removed.append(directory)
                del self.jobs[ident]
            self.cleanup_error = '; '.join(errors) or None
            if removed:
                with self.project.lock:
                    self.project.report_paths = [p for p in self.project.report_paths
                        if not any(p.is_relative_to(directory) for directory in removed)]
                    self.project.stamp = None
                self._save_progress()

    def _history_matches(self, path, *, verify):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return self._history_digest is None
        if not stat.S_ISREG(info.st_mode) or self._history_digest is None:
            return False
        stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        # Polling can reuse a previous check. Always check actual contents
        # immediately before replacing the file, even on coarse timestamps.
        if not verify and stamp == self._history_stamp:
            return True
        digest = sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        if digest.digest() != self._history_digest:
            return False
        self._history_stamp = stamp
        return True

    def _check_history(self, *, verify=True):
        path = self.directory / 'jobs.json'
        if not self._history_matches(path, verify=verify):
            raise JobHistoryConflict(
                f'{path}: Datei fehlt oder wurde extern geändert. Auftragsstarts und Bereinigung pausiert. '
                'Datei sichern und letzten Konsolenstand wiederherstellen.')

    def _history_warning(self, *, verify=False):
        try:
            self._check_history(verify=verify)
        except JobHistoryConflict as exc:
            return str(exc)
        except OSError as exc:
            return f'jobs.json konnte nicht geprüft werden ({exc}). Auftragsstarts und Bereinigung pausiert.'
        return None

    def _history_bytes(self):
        return json.dumps({'schema_version': 1, 'build': str(self.project.root), 'retention_days': self.retention_days,
                           'jobs': list(self.jobs.values())}, ensure_ascii=False).encode('utf-8')

    @property
    def recovery_warning(self):
        # Check again on each cleanup, including forced runs after settings changes.
        # Recovery files are for manual comparison only. Never read or replay them.
        prefix = 'jobs-recovery-'
        try:
            with os.scandir(self.directory) as entries:
                latest = max((entry.name for entry in entries
                              if entry.name.startswith(prefix) and entry.name.endswith('.json')
                              and self.valid_id(entry.name[len(prefix):-5])
                              and entry.is_file(follow_symlinks=False)), default=None)
        except OSError as exc:
            return f'Bereinigung pausiert. Notfallsicherungen konnten nicht geprüft werden: {exc}'
        if latest:
            return (f'Bereinigung pausiert. Neueste Notfallsicherung: {self.directory / latest}. '
                    'Alle Notfallsicherungen prüfen und aus dem Auftragsordner verschieben.')
        return None

    def _save_recovery(self):
        # Link only the fully written private file, without replacing an earlier snapshot.
        with tempfile.NamedTemporaryFile(dir=self.directory) as stream:
            stream.write(self._history_bytes())
            stream.flush()
            os.fsync(stream.fileno())
            stamp = datetime.now(timezone.utc)
            while True:
                ident = stamp.isoformat(timespec='microseconds').replace('+00:00', 'Z')
                target = self.directory / f'jobs-recovery-{ident}.json'
                try:
                    os.link(stream.name, target)
                    return target
                except FileExistsError:
                    stamp += timedelta(microseconds=1)

    def _save(self):
        content = self._history_bytes()
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
            digest = sha256(content).digest()
            self._check_history()
            if self._history_digest is None:
                # A file created concurrently at first startup must win.
                os.link(temporary, self.directory / 'jobs.json')
                temporary.unlink()
            else:
                os.replace(temporary, self.directory / 'jobs.json')
            self._history_digest = digest
            self._history_stamp = None
        except BaseException:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise
        self.persistence_error = None

    def _save_progress(self):
        """Keep irreversible transitions in memory until the snapshot can be written."""
        try:
            self._save()
        except OSError as exc:
            self.persistence_error = f'Auftragsbestand nicht gespeichert: {exc}'
            self.condition.notify_all()
            return False
        return True

    def validate(self, action, ident, options):
        self.project.reload()
        if not isinstance(action, str) or action not in ACTIONS:
            raise ValueError('Unbekannte Aktion')
        if action == 'upload':
            if ident is not None or set(options) != {'dry_run'} or type(options['dry_run']) is not bool:
                raise ValueError('Upload benötigt dry_run als Wahrheitswert, ohne Objektkennung oder weitere Optionen')
            if not self.upload_enabled:
                raise ValueError('Upload benötigt --project-root mit scripts/upload.sh und scripts/project-config.sh')
            if self.project.site.is_symlink() or not self.project.site.resolve().is_relative_to(self.project.root):
                raise ValueError('Öffentlicher Uploadordner muss innerhalb des gewählten Builds liegen')
            safe_file(self.project.site, 'manifest.json')
            index = safe_file(self.project.site, 'web-index.json')
            if not index.stat().st_size or not (self.project.site / 'rivers').is_dir():
                raise ValueError('Kein vorbereiteter Website-Build für den Upload vorhanden')
            return
        if action == 'build':
            if ident is not None or set(options) - {'mode', 'replace'} or options.get('mode') not in {'full', 'incremental'}:
                raise ValueError('Build benötigt full oder incremental, ohne Objektkennung oder zusätzliche Optionen')
            if type(options.get('replace', False)) is not bool or (options['mode'] == 'full' and options.get('replace') is not True):
                raise ValueError('Vollständigen Build einschließlich Bereinigung des Zielordners ausdrücklich auswählen')
            if not self.build_enabled:
                raise ValueError('Build benötigt --project-root mit scripts/build.sh und eine Build-Konfiguration')
            return
        if action == 'pbf_update':
            if ident is not None or (options and set(options) != {'name', 'revision'}):
                raise ValueError('Ungültige PBF-Auswahl')
            if not self.pbf_update_enabled:
                raise ValueError('PBF-Update benötigt --project-root mit scripts/update-pbf.sh und eine Build-Konfiguration')
            return
        export_options = {'confirm_missing', 'osm_retrieved', 'diagram_retrieved'} if action == 'tributaries' else set()
        if set(options) - ({'source_job'} if action in {'publish', 'publish_svg'} else {'layout', 'scale', 'recursive'} | export_options):
            raise ValueError('Unbekannte Auftragsoption')
        if options.get('layout', 'metro') not in {'metro', 'compact', 'wide'} or options.get('scale', 'uniform') not in {'uniform', 'proportional'}:
            raise ValueError('Ungültige Darstellung')
        if type(options.get('recursive', False)) is not bool:
            raise ValueError('Ungültige Rekursionsoption')
        if type(options.get('confirm_missing', False)) is not bool:
            raise ValueError('Ungültige Freigabe zur Neuanlage')
        for field in ('osm_retrieved', 'diagram_retrieved'):
            if field in options:
                value = options[field]
                if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
                    raise ValueError('Abrufdatum muss YYYY-MM-DD sein')
                datetime.strptime(value, '%Y-%m-%d')
        if action == 'publish_svg':
            source = self.jobs.get(options.get('source_job')) if self.valid_id(options.get('source_job')) else None
            if (not source or source['status'] != 'completed' or source['action'] != 'svg'
                    or source['identity'] != ident or source.get('published')):
                raise ValueError('Erfolgreiche, noch nicht übernommene SVG-Vorschau erforderlich')
            safe_file(self.directory / source['id'], 'svg-review.json')
            self.project.artifact(ident, 'svg')
            return
        if action == 'publish':
            if not self.rust_command:
                raise ValueError('Übernahme benötigt einen Rust-Worker; --rust-command beim Konsolenstart angeben')
            source = self.jobs.get(options.get('source_job')) if self.valid_id(options.get('source_job')) else None
            if (not source or source['status'] != 'completed' or source['action'] != 'rebuild'
                    or source['identity'] != ident or source.get('published')):
                raise ValueError('Erfolgreiche, noch nicht übernommene Neuberechnung erforderlich')
            safe_file(self.directory / source['id'], 'rebuild.json')
            return
        if action == 'rebuild':
            body = isinstance(ident, str) and ident.startswith('waterbody:')
            if not self.rebuild_enabled or identity(ident.split(':', 1)[1] if body else ident) is None:
                raise ValueError('Neuberechnung benötigt --pbf-input, --runtime-config und einen nativen Build')
            if body:
                if options:
                    raise ValueError('Wasserflächen verwenden keine Fluss-Layoutoptionen')
                self.project.artifact(ident, 'river_json')
                return
            if not any(r['identity'] == ident and r.get('entity_kind') != 'waterbody' for r in self.project.rows):
                raise ValueError('Fließgewässer nicht im Build oder Fehlerbericht gefunden')
            return
        if action == 'svg' and isinstance(ident, str) and ident.startswith('waterbody:'):
            if identity(ident.removeprefix('waterbody:')) is None or ident not in self.project.entries:
                raise ValueError('Gültige Kennung eines stehenden Gewässers erforderlich')
            if options:
                raise ValueError('Radiale SVGs verwenden keine Fluss-Layout- oder Abstandsoptionen')
            self.project.artifact(ident, 'river_json')
            self.project.artifact(ident, 'geojson')
            return
        if action != 'gkz':
            if identity(ident) is None:
                raise ValueError('Gültige Gewässerkennung erforderlich')
            self.project.artifact(ident, 'river_json')
            if action == 'tributaries' and not ident.startswith('Q'):
                raise ValueError('Wikidata-Export benötigt eine Q-Kennung')
        elif ident is not None:
            raise ValueError('Der GKZ-Export prüft den gesamten Build')

    @property
    def upload_enabled(self):
        return bool(self.project_root and (self.project_root / 'scripts/upload.sh').is_file()
                    and (self.project_root / 'scripts/project-config.sh').is_file())

    @property
    def build_enabled(self):
        return bool(self.config and self.project_root and (self.project_root / 'scripts/build.sh').is_file()
                    and (self.project_root / 'scripts/project-config.sh').is_file())

    def build_configuration(self, mode):
        from .admin_config import effective, parse
        raw, _, _ = self.config.read()
        _, values, _, warnings = parse(raw.decode('utf-8'))
        if warnings:
            # Reading/queueing must never evaluate trusted shell code. Resolve it
            # in the explicit job, then check the actual output before scripts/build.sh.
            return None, raw
        values = effective(values)
        self.check_build_settings(values, mode)
        values['BUILD_OUTPUT'] = str(self.project.root)
        return values, None

    def check_build_settings(self, values, mode):
        from .admin_config import validate_build_settings
        validate_build_settings(values, mode, self.project_root, self.project.root)

    @property
    def pbf_update_enabled(self):
        return bool(self.config and self.project_root and (self.project_root / 'scripts/update-pbf.sh').is_file()
                    and (self.project_root / 'scripts/project-config.sh').is_file())

    def pbf_configuration(self):
        from .admin_config import effective, parse, validate
        raw, _, _ = self.config.read()
        _, values, _, warnings = parse(raw.decode('utf-8'))
        regions = None
        if not warnings:
            value = values.get('PBF_REGIONS', '')
            validate(effective({'PBF_REGIONS': value}))
            regions = value.split()
            if not regions:
                raise ValueError('Zuerst PBF_REGIONS unter Build-Einstellungen speichern')
        # Shell configuration is evaluated only by the explicitly started updater,
        # never when reading the form. Read-only in the editor is not an execution ban.
        return raw, regions

    @property
    def rebuild_enabled(self):
        return bool(self.pbf_inputs and self.runtime_config and self.rust_command
                    and (self.project.root / '.native-build.json').is_file())

    def submit(self, action, ident=None, options=None):
        options = options or {}
        if not isinstance(options, dict):
            raise ValueError('Ungültige Optionen')
        self.validate(action, ident, options)
        configuration, regions = None, None
        if action == 'pbf_update':
            if options:
                from .admin_pbf import local_extract
                region, _, _ = local_extract(self.project_root / 'var/pbf', **options)
                configuration = self.config.read()[0]
                regions = [region]
            else:
                configuration, regions = self.pbf_configuration()
        settings, build_source = self.build_configuration(options['mode']) if action == 'build' else (None, None)
        with self.condition:
            self._check_history()
            if action in {'pbf_update', 'upload'} and any(j['action'] == action and j['status'] in {'queued', 'running'}
                    and (action == 'upload' or not options or not j['options']
                         or j['options']['name'] == options['name']) for j in self.jobs.values()):
                label = 'PBF-Update' if action == 'pbf_update' else 'Upload'
                raise ValueError(f'Ein {label} wartet bereits oder läuft noch. Erst nach Abschluss erneut starten.')
            if self.stopping or sum(j['status'] in {'queued', 'running'} for j in self.jobs.values()) >= 20:
                raise ValueError('Die Auftragswarteschlange ist voll oder wird beendet')
            job = dict(id=self.new_id(), action=action, identity=ident, options=options,
                       status='queued', created=now(), error=None, returncode=None)
            self._add_job_names([job])
            if regions is not None:
                job['regions'] = regions
            if settings is not None:
                job['build_settings'] = settings
            directory = self.directory / job['id']
            directory.mkdir(mode=0o700)
            with ExitStack() as rollback:
                rollback.callback(shutil.rmtree, directory)
                if build_source is not None:
                    with (directory / 'build-source.conf').open('xb') as stream:
                        os.fchmod(stream.fileno(), 0o600)
                        stream.write(build_source)
                if configuration is not None:
                    with (directory / 'pbf-update.conf').open('xb') as stream:
                        os.fchmod(stream.fileno(), 0o600)
                        stream.write(configuration)
                self.jobs[job['id']] = job
                rollback.callback(self.jobs.pop, job['id'])
                self._save()
                rollback.pop_all()
            self.condition.notify()
            return dict(job)

    def command(self, job):
        directory = self.directory / job['id']
        action, ident, options = job['action'], job['identity'], job['options']
        self.validate(action, ident, options)
        if action == 'publish_svg':
            command = [sys.executable, '-m', 'flussdiagramme.admin_svg_publish', '--output', str(self.project.root),
                       '--source-dir', str(self.directory / options['source_job']), '--job-dir', str(directory),
                       '--identity', ident]
        elif action == 'upload':
            # Upload exactly the selected public tree, independent of later config edits.
            with (directory / 'upload.conf').open('x', encoding='utf-8') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write('BUILD_OUTPUT=' + shlex.quote(str(self.project.site)) + '\n')
            command = ['sh', str(self.project_root / 'scripts/upload.sh'), '--transfer', '--source',
                       str(self.project.site), '--non-interactive']
            if options['dry_run']:
                command.append('--dry-run')
        elif action == 'build':
            if (directory / 'build-source.conf').exists():
                safe_file(directory, 'build-source.conf')
                return [sys.executable, '-m', 'flussdiagramme.admin_build',
                        '--project-root', str(self.project_root), '--output', str(self.project.root),
                        '--job-dir', str(directory), '--mode', options['mode']]
            settings = job.get('build_settings')
            self.check_build_settings(settings, options['mode'])
            with (directory / 'build.conf').open('x', encoding='utf-8') as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(''.join(key + '=' + shlex.quote(value) + '\n' for key, value in sorted(settings.items())))
            command = ['sh', str(self.project_root / 'scripts/build.sh')]
            if options['mode'] == 'incremental':
                command.append('--incremental')
        elif action == 'pbf_update':
            safe_file(directory, 'pbf-update.conf')
            command = ['sh', str(self.project_root / 'scripts/update-pbf.sh'), '--download', '--require-regions']
            if options:
                from .admin_pbf import local_extract
                region, _, _ = local_extract(self.project_root / 'var/pbf', **options)
                command.append(region)
        elif action in {'rebuild', 'publish'}:
            command = [sys.executable, '-m', 'flussdiagramme.admin_rebuild', '--output', str(self.project.root),
                       '--job-dir', str(directory), '--river-id', ident, '--rust-command', self.rust_command]
            if action == 'publish':
                command += ['--publish-from', str(self.directory / options['source_job'])]
            else:
                command += ['--runtime-config', self.runtime_config, '--osmium-command', self.osmium_command,
                            '--native-cache-mib', self.native_cache_mib, '--layout', options.get('layout', 'metro'),
                            '--scale', options.get('scale', 'uniform')]
                for path in self.pbf_inputs:
                    command += ['--pbf-input', path]
        elif action == 'svg':
            source = self.project.artifact(ident, 'river_json')
            bundled = self.project.entries[ident].get('artifacts', {}).get('browser_diagram')
            if bundled:
                model = read_json(source)
                geometry = model.pop('geojson')
                (directory / 'model.json').write_text(json.dumps(model), encoding='utf-8')
            else:
                shutil.copyfile(source, directory / 'model.json')
            from .admin_svg_publish import prepare
            context = prepare(self.project, ident, directory)
            if self.project.entries[ident].get('entity_kind') == 'waterbody':
                if bundled:
                    (directory / 'geometry.geojson').write_text(json.dumps(geometry), encoding='utf-8')
                else:
                    shutil.copyfile(self.project.artifact(ident, 'geojson'), directory / 'geometry.geojson')
                command = [sys.executable, '-m', 'flussdiagramme.admin_svg',
                           '--model-input', str(directory / 'model.json'),
                           '--geojson-input', str(directory / 'geometry.geojson'),
                           '--svg-output', str(directory / 'preview.svg')]
                if context.get('data-embedded') == 'false':
                    command.append('--standalone')
            else:
                command = [sys.executable, '-m', 'flussdiagramme.cli', '--river-json-input', str(directory / 'model.json'),
                           '--svg-output', str(directory / 'preview.svg'), '--layout-preset', options.get('layout', 'metro'),
                           '--vertical-scale', options.get('scale', 'uniform'), '--waterway-link-mode', 'none']
                if context.get('data-embedded') == 'true':
                    command.append('--embedded')
                mode = context.get('data-waterway-link-mode')
                if mode in {'direct', 'host', 'none'}:
                    command[command.index('--waterway-link-mode') + 1] = mode
            if self.rust_command:
                command += ['--rust-command', self.rust_command]
        elif action == 'tributaries':
            command = [sys.executable, '-m', 'flussdiagramme.wikidata_tributaries', ident,
                       '--dist', str(self.project.site), '--quickstatements', str(directory / 'statements.qs'),
                       '--review', str(directory / 'review.md'), '--review-json', str(directory / 'review.json'), '--maxlag', '5']
            if options.get('recursive'):
                command.append('--recursive')
            for field in ('osm_retrieved', 'diagram_retrieved'):
                if field in options:
                    command.extend(['--' + field.replace('_', '-'), options[field]])
            if options.get('confirm_missing'):
                command.append('--confirm-missing')
        else:
            command = [sys.executable, '-m', 'flussdiagramme.wikidata_gkz', '--output', str(self.project.root),
                       '--review', str(directory / 'review.csv'), '--quickstatements', str(directory / 'statements.qs'), '--maxlag', '5']
        return command

    def _latest_export_jobs(self, finishing=None):
        latest = {}
        for job in sorted(self.jobs.values(), key=lambda job: job.get('created', ''), reverse=True):
            if (job['status'] == 'completed' or job is finishing) and job['action'] in EXPORT_REVIEWS:
                latest.setdefault((job['action'], job.get('identity')), job)
        return latest

    def _refresh_export_reports(self, finishing=None):
        with self.condition:
            # Include the successful export before exposing its final status.
            latest = self._latest_export_jobs(finishing)
            managed = {(self.directory / job['id'] / name).resolve()
                       for job in self.jobs.values()
                       for name in EXPORT_REVIEWS.get(job['action'], ())}
            reports = []
            for job in latest.values():
                for name in EXPORT_REVIEWS[job['action']]:
                    try:
                        reports.append(safe_file(self.directory / job['id'], name))
                    except ValueError:
                        continue
            with self.project.lock:
                paths = reports + [path for path in self.project.report_paths if path not in managed]
                if paths != self.project.report_paths:
                    self.project.report_paths = paths
                    self.project.stamp = None

    def _reports(self, job):
        if job['action'] in EXPORT_REVIEWS:
            self._refresh_export_reports(job)
            return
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
                self.condition.wait_for(lambda: self.stopping or self.persistence_error
                                        or any(j['status'] == 'queued' for j in self.jobs.values()), timeout=3600)
                if self.stopping:
                    return
                if self._history_warning() or (self.persistence_error and not self._save_progress()):
                    self.condition.wait(timeout=5)
                    continue
                self.cleanup()
                if self.persistence_error or not any(j['status'] == 'queued' for j in self.jobs.values()):
                    continue
                job = next(j for j in self.jobs.values() if j['status'] == 'queued')
                job.update(status='running', started=now())
                try:
                    self._save()
                except JobHistoryConflict:
                    # No process has started. Keep the original queue position
                    # and let the normal history check resume this job.
                    job['status'] = 'queued'
                    del job['started']
                    self.condition.wait(timeout=5)
                    continue
                except OSError as exc:
                    job.update(status='failed', finished=now(), error=f'Auftrag nicht gestartet: {exc}')
                    self._save_progress()
                    self.condition.notify_all()
                    continue
                self.current = job['id']
            status, error = 'failed', None
            try:
                from .admin_rebuild import build_lock
                with (build_lock(self.project.root) if job['action'] == 'upload' else
                      nullcontext() if job['action'] in {'publish', 'publish_svg', 'build'} else build_read_lock(self.project.root)), \
                     (pbf_update_lock(self.project_root) if job['action'] in {'pbf_update', 'build'} else nullcontext()):
                    if job['action'] == 'build':
                        # Preflight only: the native child must acquire its own exclusive locks.
                        with build_read_lock(self.project.root):
                            pass
                    command = self.command(job)
                    with (self.directory / job['id'] / 'output.log').open('wb') as log:
                        with self.condition:
                            if job.get('cancel_requested'):
                                raise ValueError('Auftrag abgebrochen')
                            extra = {}
                            if job['action'] == 'pbf_update':
                                extra['env'] = dict(os.environ, FLUSSDIAGRAMME_CONFIG=str(self.directory / job['id'] / 'pbf-update.conf'))
                            elif job['action'] == 'build':
                                extra['env'] = dict(os.environ, FLUSSDIAGRAMME_CONFIG=str(self.directory / job['id'] / 'build.conf'))
                            elif job['action'] == 'upload':
                                extra['env'] = dict(os.environ, FLUSSDIAGRAMME_CONFIG=str(self.directory / job['id'] / 'upload.conf'))
                            self.process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True, **extra)
                        code = self.process.wait()
                    # Keep the public status running until the results are ready.
                    with self.condition:
                        self.process = None
                        job['returncode'] = code
                        cancelled = job.get('cancel_requested')
                    if cancelled:
                        status = 'cancelled'
                    elif code:
                        error = f'Programm beendet mit Status {code}; siehe Protokoll.'
                    else:
                        status = 'completed'
                        if job['action'] == 'svg':
                            from .admin_svg_publish import finish
                            finish(self.project, job['identity'], self.directory / job['id'])
                    if job['action'] == 'publish':
                        from .admin_rebuild import build_lock, recover
                        with build_lock(self.project.root, exclusive=True):
                            recover(self.project.root)
                            self.project.stamp = None
                            self.project.reload()
                            applied = self.project.publications.get(job['options']['source_job'])
                        if applied:
                            with self.condition:
                                self.jobs[job['options']['source_job']]['published'] = applied
                            status, error = 'completed', None
                    if job['action'] == 'publish_svg' and self._svg_receipt(job):
                        status, error = 'completed', None
                    if status == 'completed':
                        if job['action'] == 'build':
                            self.project.stamp = None
                            self.project.reload()
                            if not (self.project.site / 'manifest.json').is_file():
                                raise ValueError('Build ohne Manifest beendet; siehe Auftragsprotokoll')
                        self._reports(job)
            except Exception as exc:
                status = 'cancelled' if job.get('cancel_requested') else 'failed'
                error = str(exc)
            finally:
                with self.condition:
                    self.process, self.current = None, None
                    job.update(finished=now(), error=error, status=status)
                    self._save_progress()
                    self.condition.notify_all()

    def cancel(self, job_id):
        with self.condition:
            job = self.jobs.get(job_id)
            if job is None:
                raise ValueError('Auftrag nicht gefunden')
            if job['status'] not in {'queued', 'running'} or job.get('returncode') is not None:
                return
            process = self.process if self.current == job_id else None
            if process is not None and process.poll() is not None:
                return
            job['cancel_requested'] = True
            if job['status'] == 'queued':
                job.update(status='cancelled', finished=now())
            self._save_progress()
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

    def _svg_receipt(self, job):
        from .admin_svg_publish import applied
        source_id = job['options']['source_job']
        source = self.jobs.get(source_id)
        if not source or source.get('published'):
            return
        timestamp = applied(self.project.root, self.directory / source_id,
                            self.directory / job['id'], job['identity'])
        if timestamp:
            with self.condition:
                source['published'] = timestamp
        return bool(timestamp)

    @staticmethod
    def _qs_count(path):
        from .admin_quickstatements import command_count
        info = path.stat()
        return command_count(path, (info.st_ino, info.st_size, info.st_mtime_ns))

    def collect_export(self, job_id, selected):
        with self.condition:
            job = self.jobs.get(job_id) if isinstance(job_id, str) else None
            if (not job or job['action'] not in EXPORT_REVIEWS or job['status'] != 'completed'
                    or type(selected) is not bool):
                raise ValueError('Abgeschlossener Wikidata-Export erforderlich.')
            if selected:
                if job.get('qs_added'):
                    return
                if job is not self._latest_export_jobs()[(job['action'], job.get('identity'))]:
                    raise ValueError('Dieser Export wurde bereits ersetzt.')
                if not self._qs_count(self.file(job_id, 'statements.qs')):
                    raise ValueError('Der Export enthält keine QuickStatements.')
            updated = dict(job)
            if selected:
                updated['qs_added'] = now()
            else:
                updated.pop('qs_added', None)
            self.jobs[job_id] = updated
            try:
                self._save()
            except OSError:
                self.jobs[job_id] = job
                raise

    def collected_statements(self):
        from .admin_quickstatements import combine
        with self.condition:
            jobs = sorted((j for j in self.jobs.values() if j.get('qs_added')), key=lambda j: j['qs_added'])
            return combine(self.file(j['id'], 'statements.qs') for j in jobs)

    def listing(self, *, include_state=False):
        with self.condition:
            result = []
            latest = self._latest_export_jobs()
            for job in sorted(self.jobs.values(), key=lambda job: job.get('created', ''), reverse=True):
                item = dict(job)
                directory = self.directory / job['id']
                item['files'] = []
                item['can_publish'] = bool(self.rust_command and job['action'] == 'rebuild' and job['status'] == 'completed'
                    and not job.get('published') and (directory / 'rebuild.json').is_file())
                item['can_publish_svg'] = bool(job['action'] == 'svg' and job['status'] == 'completed'
                    and not job.get('published') and (directory / 'svg-review.json').is_file())
                for path in sorted(directory.iterdir()) if directory.is_dir() and job['status'] == 'completed' else []:
                    if path.name not in {'model.json', 'svg-source.json', 'svg-review.json'} and path.suffix in {'.svg', '.csv', '.json', '.md', '.qs'}:
                        try:
                            result_file = safe_file(directory, path.name)
                            if path.name == 'statements.qs':
                                item['qs_count'] = self._qs_count(result_file)
                            item['files'].append(path.name)
                        except (OSError, ValueError):
                            pass
                names = EXPORT_REVIEWS.get(job['action'])
                if names and job['status'] == 'completed':
                    item['superseded_export'] = latest[(job['action'], job.get('identity'))]['id'] != job['id']
                    if not item['superseded_export'] and names[0] in item['files']:
                        item['review_source'] = report_source(directory / names[0])
                result.append(item)
            if include_state:
                return dict(jobs=result, persistence_error=self.persistence_error, history_warning=self._history_warning(),
                            recovery_warning=self.recovery_warning, cleanup_error=self.cleanup_error)
            return result

    def file(self, job_id, name):
        with self.condition:
            if job_id not in self.jobs or name in {'model.json', 'svg-source.json', 'svg-review.json'} or Path(name).name != name:
                raise ValueError('Datei nicht gefunden')
            if name != 'output.log' and self.jobs[job_id]['status'] != 'completed':
                raise ValueError('Ergebnis ist erst nach erfolgreichem Abschluss verfügbar')
            if name != 'output.log' and Path(name).suffix not in {'.svg', '.csv', '.json', '.md', '.qs'}:
                raise ValueError('Dateityp nicht freigegeben')
            return safe_file(self.directory / job_id, name)

    def wikidata_osm_change(self, job_id, qids=None):
        from .admin_wikidata_osm import prepare_osm_change

        with self.condition:
            job = self.jobs.get(job_id) if isinstance(job_id, str) else None
            if not job or job['action'] != 'tributaries':
                raise ValueError('Ein abgeschlossener Wikidata-Zufluss-Export ist erforderlich.')
            statements = self.file(job_id, 'statements.qs').read_text(encoding='utf-8')
        return prepare_osm_change(statements, qids)

    def delete_pbf(self, name, revision):
        from .admin_config import pbf_inventory, pbf_revision
        if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*[.]osm[.]pbf', name)
                or not isinstance(revision, str) or len(revision) > 256):
            raise ValueError('Gültiger PBF-Dateiname und Dateistand erforderlich')
        if not self.project_root:
            raise ValueError('PBF-Verzeichnis benötigt --project-root')
        with self.condition:
            if self.stopping or any(j['status'] in {'queued', 'running'} for j in self.jobs.values()):
                raise ValueError('PBF-Dateien erst nach Abschluss aller Aufträge löschen')
            with pbf_update_lock(self.project_root):
                directory = self.project_root / 'var/pbf'
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode) or pbf_revision(info) != revision:
                        raise ValueError('PBF-Datei wurde geändert. Dateiliste neu laden und erneut prüfen.')
                    os.unlink(name, dir_fd=fd)
                finally:
                    os.close(fd)
                return dict(pbf_files=pbf_inventory(directory))

    def flush_pending(self):
        with self.condition:
            if self.persistence_error:
                self._save()

    def prepare_shutdown(self):
        with self.condition:
            if any(j['status'] in {'queued', 'running'} for j in self.jobs.values()):
                raise ValueError('Konsole nicht beendet: Zuerst laufende und wartende Aufträge abschließen oder abbrechen.')
            self.flush_pending()
            self.stopping = True
            self.condition.notify_all()

    def close(self):
        with self.condition:
            self.stopping = True
            active = [j['id'] for j in self.jobs.values() if j['status'] in {'queued', 'running'}]
            self.condition.notify_all()
        for job_id in active:
            self.cancel(job_id)
        # Post-processing can outlive the child process. The worker still
        # writes jobs.json in its finally block and needs the directory lock.
        self.thread.join()
        with self.condition:
            if self.file_lock.closed:
                return
            try:
                if self.persistence_error and not self._save_progress():
                    print(self.persistence_error, file=sys.stderr)
                    try:
                        snapshot = self._save_recovery()
                    except OSError as exc:
                        print(f'Notfallsicherung in {self.directory} fehlgeschlagen: {exc}. '
                              'Ungespeicherte Statusänderungen gehen verloren.', file=sys.stderr)
                    else:
                        print(f'Notfallsicherung der Aufträge gespeichert: {snapshot}', file=sys.stderr)
            finally:
                self.file_lock.close()
