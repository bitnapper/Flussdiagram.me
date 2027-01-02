"""Edit literal operational shell assignments without evaluating configuration code."""
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import fcntl
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import tempfile
import threading


# Match scripts/project-config.sh and scripts/build.sh; empty worker/runtime use script defaults.
FIELDS = [
    dict(key='PBF_REGIONS', label='Geofabrik-Extrakte', default='', placeholder='europe/dach', help='Durch Leerzeichen trennen. Pflicht, wenn PBF-Dateien nicht per --pbf-input angegeben werden.'),
    dict(key='BUILD_OUTPUT', label='Ausgabeordner', default='dist-germany'),
    dict(key='BUILD_ENGINE', label='Build-Engine', default='rust', choices=['rust']),
    dict(key='BUILD_BROWSER_DIAGRAMS', label='Diagramme im Browser', default='1', choices=['0', '1'],
         help='1 (Standard) verwendet WebAssembly und eine komprimierte JSON-Datei je Gewässer. Benötigt wasm32-unknown-unknown. 0 erzeugt statische SVGs.'),
    dict(key='BUILD_JOBS', label='Parallele Worker', default='auto', help='auto oder positive Ganzzahl; für Rust höchstens 32.'),
    dict(key='BUILD_NATIVE_CACHE_MIB', label='Natives Speicherbudget in MiB', default='auto', help='auto oder positive MiB-Zahl; keine Begrenzung des gesamten Prozessspeichers.'),
    dict(key='BUILD_RUST_COMMAND', label='Rust-Worker', default='', placeholder='rust/catalogue-geometry/target/release/flussdiagramme-catalogue-geometry'),
    dict(key='BUILD_RUNTIME_CONFIG', label='Native Runtime-Konfiguration', default='', placeholder='config/native-runtime.json'),
    dict(key='BUILD_CATCHMENTS', label='Amtliche Einzugsgebiete', default='catchment-de', choices=['catchment-de', 'nlwkn', 'none']),
    dict(key='BUILD_CATCHMENT_JOBS', label='Worker für Einzugsgebiete', default='4'),
    dict(key='BUILD_CATCHMENT_CACHE', label='Einzugsgebiets-Cache', default='var/catchments/catchment-de.zip'),
]
KEYS = {field['key'] for field in FIELDS}
ASSIGNMENT = re.compile(r'(?P<prefix>[ \t]*(?:export[ \t]+)?)(?P<key>[A-Za-z_][A-Za-z0-9_]*)=(?P<value>.*)\Z')
REGION = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)*\Z')
LIMIT = 128 * 1024
OVERRIDE_BEGIN = '# BEGIN FLUSSDIAGRAMME ADMIN SETTINGS'
OVERRIDE_END = '# END FLUSSDIAGRAMME ADMIN SETTINGS'


class ConfigConflict(ValueError):
    pass


def pbf_revision(info):
    return f'{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}'


def pbf_inventory(directory):
    """Inspect complete local downloads without reading their potentially huge contents."""
    rows = []
    for path in sorted(Path(directory).glob('*.osm.pbf')):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            rows.append(dict(name=path.name, bytes=info.st_size, modified=info.st_mtime, revision=pbf_revision(info)))
    return rows


def literal(source):
    """A single shell word and optional comment, allowing quotes/escaped literals."""
    quote, escaped, comment, boundary = None, False, '', False
    value = []
    for index, char in enumerate(source):
        if escaped:
            # In double quotes only these four characters lose their backslash.
            if quote == '"' and char not in '$`"\\':
                value.append('\\')
            value.append(char)
            escaped = False
            continue
        if quote != "'" and char == '\\':
            if boundary:
                raise ValueError('mehrere Shell-Wörter')
            escaped = True
        elif quote:
            if char == quote:
                quote = None
            elif quote == '"' and char in '$`':
                raise ValueError('dynamischer Shell-Ausdruck')
            else:
                value.append(char)
        elif char == '#' and boundary:
            comment = ' ' + source[index:]
            break
        elif char.isspace():
            boundary = True
        else:
            if boundary:
                raise ValueError('mehrere Shell-Wörter')
            if char in "'\"":
                quote = char
            elif char in '$`;&|<>()~':
                raise ValueError('Shell-Ausdruck oder -Anweisung')
            else:
                value.append(char)
    if quote or escaped:
        raise ValueError('mehrzeilige oder unvollständige Zuweisung')
    return ''.join(value), comment


def parse(content):
    lines, values, positions, warnings = content.splitlines(keepends=True), {}, {}, []
    for index, raw in enumerate(lines):
        line = raw.rstrip('\r\n')
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = ASSIGNMENT.fullmatch(line)
        try:
            if match is None:
                raise ValueError('keine einfache Zuweisung')
            value, comment = literal(match['value'])
            if match['key'] in KEYS:
                if match['key'] in positions:
                    raise ValueError('mehrfache Zuweisung derselben Einstellung')
                values[match['key']] = value
                positions[match['key']] = (index, match['prefix'], comment)
        except ValueError as exc:
            warnings.append(f'Zeile {index + 1}: {exc}. Datei im Texteditor bearbeiten.')
    return lines, values, positions, warnings


def shell_syntax_valid(content):
    """Parse only; never source a configuration or run its substitutions."""
    if content.rstrip().endswith('\\'):
        return False
    try:
        def parses(source):
            result = subprocess.run(['sh', '-n'], input=source.encode('utf-8'),
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)
            return result.returncode == 0 and not result.stderr
        # Some POSIX shells silently accept an unfinished heredoc at EOF.
        # A complete top-level file must reject this deliberately invalid trailer.
        return parses(content) and not parses(content + '\n)\n')
    except (OSError, subprocess.TimeoutExpired):
        return False


def editor_state(content):
    lines, values, positions, warnings = parse(content)
    prefix, overrides = content, {}
    # Recognize only a complete, literal, known-key block at EOF. Never consume
    # similarly named comments within an unfinished quote, conditional or heredoc.
    if lines and lines[-1].rstrip('\r\n') == OVERRIDE_END:
        for index in range(len(lines) - 2, -1, -1):
            if lines[index].rstrip('\r\n') != OVERRIDE_BEGIN:
                continue
            candidate = ''.join(lines[:index])
            body = ''.join(lines[index + 1:-1])
            _, block_values, _, block_warnings = parse(body)
            known = all(ASSIGNMENT.fullmatch(line.rstrip('\r\n')) and
                ASSIGNMENT.fullmatch(line.rstrip('\r\n'))['key'] in KEYS
                for line in lines[index + 1:-1])
            if block_values and not block_warnings and known and shell_syntax_valid(candidate):
                prefix, overrides = candidate, block_values
            break
    complex_file = bool(warnings or overrides)
    dynamic = set()
    if complex_file:
        _, values, _, _ = parse(prefix)
        counts, opaque = {}, False
        for line in prefix.splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            match = ASSIGNMENT.fullmatch(line)
            if match is None:
                opaque = True
                continue
            key = match['key']
            if key in KEYS:
                counts[key] = counts.get(key, 0) + 1
                try: literal(match['value'])
                except ValueError: dynamic.add(key)
        dynamic.update(key for key, count in counts.items() if count > 1)
        if opaque: dynamic.update(KEYS)
        for key in dynamic: values.pop(key, None)
        values.update(overrides)
        dynamic.difference_update(overrides)
    read_only = complex_file and not shell_syntax_valid(content)
    notices = (['Shell-Syntax ungültig oder unvollständig; Datei im Texteditor korrigieren.'] if read_only else
        ['Shell-Konfiguration wird nicht ausgeführt. Änderungen werden am Dateiende als feste Werte ergänzt.'] if complex_file else [])
    return dict(lines=lines, values=values, positions=positions, dynamic=dynamic,
        override_mode=complex_file, prefix=prefix, overrides=overrides,
        read_only=read_only, warnings=notices)


def effective(values):
    result = {field['key']: field['default'] for field in FIELDS}
    result.update(values)
    return result


def validate(values):
    for field in FIELDS:
        value = values[field['key']]
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError(f'{field["key"]}: ungültiger oder zu langer Wert')
        if field.get('choices') and value not in field['choices']:
            raise ValueError(f'{field["key"]}: erlaubt sind {", ".join(field["choices"])}')
    regions = values['PBF_REGIONS'].split()
    if any(not REGION.fullmatch(region) for region in regions):
        raise ValueError('PBF_REGIONS: vollständige Geofabrik-Pfade angeben, z. B. europe/dach')
    names = [region.rsplit('/', 1)[-1] for region in regions]
    if len(names) != len(set(names)):
        raise ValueError('PBF_REGIONS: Extrakte müssen verschiedene PBF-Dateinamen ergeben')
    for key in ('BUILD_JOBS', 'BUILD_NATIVE_CACHE_MIB', 'BUILD_CATCHMENT_JOBS'):
        value = values[key]
        if value == 'auto' and key != 'BUILD_CATCHMENT_JOBS':
            continue
        if not re.fullmatch(r'[1-9][0-9]{0,18}', value):
            raise ValueError(f'{key}: positive Ganzzahl' + (' oder auto' if key != 'BUILD_CATCHMENT_JOBS' else '') + ' erforderlich')
        if (key == 'BUILD_CATCHMENT_JOBS' or key == 'BUILD_JOBS' and values['BUILD_ENGINE'] == 'rust') and int(value) > 32:
            raise ValueError(f'{key}: höchstens 32 Worker erlaubt')
    if not values['BUILD_OUTPUT'].strip() or os.path.normpath(values['BUILD_OUTPUT']) in ('/', '.', '..'):
        raise ValueError('BUILD_OUTPUT: eigener Build-Ausgabeordner erforderlich')
    if not values['BUILD_CATCHMENT_CACHE'].strip():
        raise ValueError('BUILD_CATCHMENT_CACHE darf nicht leer sein')


def validate_build_settings(values, mode, project_root, build_root):
    """Validate resolved settings before the operational script can clean output."""
    if not isinstance(values, dict) or set(values) != KEYS:
        raise ValueError('Ungültige Build-Einstellungen')
    validate(values)
    output = (project_root / values['BUILD_OUTPUT']).resolve()
    if output != build_root:
        raise ValueError('BUILD_OUTPUT muss dem geöffneten Build entsprechen; Konfiguration oder --output anpassen')
    if not values['PBF_REGIONS'].split():
        raise ValueError('Zuerst PBF_REGIONS unter Build-Einstellungen speichern')
    if mode == 'full' and (output.parent != project_root or not output.name.startswith('dist-') or output.name == 'dist-'):
        raise ValueError('Vollständiger Build benötigt einen dist-*-Ordner direkt im Projekt-Checkout')


class ConfigEditor:
    def __init__(self, path, build_root, *, project_root=None):
        path = Path(path).absolute()
        self.path = path.parent.resolve() / path.name
        if self.path.resolve().is_relative_to(build_root.resolve()):
            raise ValueError('Build-Konfiguration muss außerhalb des Ausgabeordners liegen')
        self.creation_values = effective({'PBF_REGIONS': 'europe/dach', 'BUILD_OUTPUT': str(build_root.resolve())})
        self.pbf_directory = Path(project_root or build_root.parent).resolve() / 'var/pbf'
        self.lock = threading.RLock()

    def initialize(self, build_root):
        """Create startup defaults once, never replacing an existing configuration."""
        if self.read()[1] is not None:
            return False
        with self.lock, self.exclusive():
            if self.read()[1] is not None:
                return False
            values = effective({'PBF_REGIONS': 'europe/dach', 'BUILD_OUTPUT': str(Path(build_root).resolve())})
            validate(values)
            content = '# Build-Einstellungen; bearbeitbar in flussdiagramme-admin.\n' + ''.join(
                field['key'] + '=' + shlex.quote(values[field['key']]) + '\n' for field in FIELDS)
            with tempfile.NamedTemporaryFile(dir=self.path.parent) as stream:
                stream.write(content.encode('utf-8')); stream.flush(); os.fsync(stream.fileno())
                try:
                    # Unlike replace(), this also preserves files created by an external editor meanwhile.
                    os.link(stream.name, self.path)
                except FileExistsError:
                    return False
            return True

    def read(self):
        if self.path.is_symlink():
            raise ValueError('Build-Konfiguration darf kein Symlink sein')
        if not self.path.exists():
            return b'', None, 0o600
        # Non-blocking open prevents a misconfigured FIFO/device from hanging the HTTP worker.
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
                raise ValueError('Build-Konfiguration ist keine kleine reguläre Datei')
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError('Build-Konfiguration ist zu groß')
        return raw, sha256(raw).hexdigest(), stat.S_IMODE(info.st_mode)

    def snapshot(self):
        with self.lock:
            raw, revision, _ = self.read()
            try:
                state = editor_state(raw.decode('utf-8'))
            except UnicodeDecodeError:
                raise ValueError('Build-Konfiguration muss UTF-8 verwenden') from None
            current = self.creation_values.copy() if revision is None else effective({
                'BUILD_OUTPUT': self.creation_values['BUILD_OUTPUT'], **state['values']})
            problems = list(state['warnings'])
            try:
                validate({**current, 'BUILD_ENGINE': 'rust'} if 'BUILD_ENGINE' in state['dynamic'] else current)
            except ValueError as exc:
                problems.append(str(exc))
            if ('BUILD_OUTPUT' not in state['dynamic'] and
                    (self.pbf_directory.parent.parent / current['BUILD_OUTPUT']).resolve() != Path(self.creation_values['BUILD_OUTPUT'])):
                problems.append('BUILD_OUTPUT passt nicht zum geöffneten Build. Speichern öffnet den eingetragenen Ordner für neue Aufträge. Zum Beibehalten den geöffneten Ordner übernehmen.')
            return dict(path=str(self.path), revision=revision, read_only=state['read_only'], warnings=problems,
                        build_output=self.creation_values['BUILD_OUTPUT'],
                        pbf_directory=str(self.pbf_directory), pbf_files=pbf_inventory(self.pbf_directory),
                        fields=[{**field, 'value': '' if field['key'] in state['dynamic'] else current[field['key']],
                            'dynamic': field['key'] in state['dynamic'],
                            'explicit': field['key'] in state['values'] or field['key'] in state['dynamic']} for field in FIELDS])

    @contextmanager
    def exclusive(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        path = self.path.with_name(self.path.name + '.admin.lock')
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, 'a+b') as lock:
            if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
                raise ValueError('Ungültige Konfigurationssperre')
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ConfigConflict('Konfiguration wird gerade bearbeitet. Später erneut versuchen.') from None
            yield

    @contextmanager
    def _staged_file(self, content, mode):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                os.fchmod(stream.fileno(), mode)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            yield temporary
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def trim_backups(self):
        prefix = self.path.name + '.admin-backup-'
        candidates = []
        for path in self.path.parent.iterdir():
            if path.name.startswith(prefix):
                info = path.lstat()
                if stat.S_ISREG(info.st_mode):
                    candidates.append((info.st_mtime_ns, path.name, path))
        for _, _, path in sorted(candidates, reverse=True)[3:]:
            path.unlink()

    def save(self, revision, updates, *, prepare_output=None):
        if not isinstance(updates, dict) or set(updates) - KEYS:
            raise ValueError('Unbekannte Build-Einstellung')
        with self.lock, self.exclusive():
            raw, current_revision, mode = self.read()
            if revision != current_revision:
                raise ConfigConflict('Konfiguration wurde zwischenzeitlich geändert. Neu laden und Änderungen erneut prüfen.')
            if current_revision is None:
                # Saving is also an explicit request to create the file, including
                # displayed defaults even when no individual setting was changed.
                updates = {**self.creation_values, **updates}
            try:
                state = editor_state(raw.decode('utf-8'))
            except UnicodeDecodeError:
                raise ValueError('Build-Konfiguration muss UTF-8 verwenden') from None
            if state['read_only']:
                raise ValueError('Ungültige oder unvollständige Shell-Syntax; Datei im Texteditor korrigieren')
            if 'BUILD_OUTPUT' not in state['values'] and 'BUILD_OUTPUT' not in state['dynamic']:
                updates = {'BUILD_OUTPUT': self.creation_values['BUILD_OUTPUT'], **updates}
            lines, current, positions = state['lines'], state['values'], state['positions']
            values = {**current, **updates}
            checked = effective(values)
            if 'BUILD_ENGINE' in state['dynamic'] and 'BUILD_ENGINE' not in updates:
                # Its actual value is unknown until execution; don't apply the
                # native worker limit until execution.
                checked['BUILD_ENGINE'] = 'rust'
            validate(checked)
            newline = '\r\n' if b'\r\n' in raw else '\n'
            for field in ([] if state['override_mode'] else FIELDS):
                key = field['key']
                if key not in updates or updates[key] == current.get(key):
                    continue
                assignment = key + '=' + shlex.quote(updates[key])
                if key in positions:
                    index, prefix, comment = positions[key]
                    lines[index] = prefix + assignment + comment + newline
                else:
                    if lines and not lines[-1].endswith(('\n', '\r')):
                        lines[-1] += newline
                    lines.append(assignment + newline)
            if state['override_mode']:
                changed = {key:value for key,value in updates.items()
                    if key in state['dynamic'] or value != current.get(key)}
                overrides = {**state['overrides'], **changed}
                if overrides == state['overrides']:
                    content = raw
                else:
                    prefix = state['prefix']
                    if prefix and not prefix.endswith(('\n', '\r')): prefix += newline
                    block = newline.join([OVERRIDE_BEGIN,
                        *(key + '=' + shlex.quote(value) for key,value in sorted(overrides.items())), OVERRIDE_END]) + newline
                    content = (prefix + block).encode('utf-8')
            else:
                content = ''.join(lines).encode('utf-8')
            if len(content) > LIMIT:
                raise ValueError('Die gespeicherte Konfiguration würde zu groß werden')
            if prepare_output and ('BUILD_OUTPUT' in updates or 'BUILD_OUTPUT' not in state['dynamic']):
                prepare_output(checked['BUILD_OUTPUT'])
            if content == raw:
                return {**self.snapshot(), 'saved': False, 'backup': None}
            backup = None
            with ExitStack() as staged:
                if current_revision is not None:
                    previous = staged.enter_context(self._staged_file(raw, 0o600))
                temporary = staged.enter_context(self._staged_file(content, mode & 0o777))
                if self.read()[1] != current_revision:
                    raise ConfigConflict('Konfiguration während des Speicherns geändert. Neu laden.')
                if current_revision is None:
                    try:
                        os.link(temporary, self.path)
                    except FileExistsError:
                        raise ConfigConflict('Konfiguration während des Speicherns angelegt. Neu laden.') from None
                else:
                    # Only publish a complete backup, without overwriting an existing one.
                    stamp = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
                    backup = self.path.with_name(f'{self.path.name}.admin-backup-{stamp}-{previous.name}')
                    os.link(previous, backup)
                    try:
                        os.replace(temporary, self.path)
                    except OSError:
                        backup.unlink(missing_ok=True)
                        raise
            result = {**self.snapshot(), 'saved': True, 'backup': str(backup) if backup else None}
            if backup:
                try:
                    self.trim_backups()
                except OSError as exc:
                    result['warnings'].append(f'Gespeichert; alte Sicherungen konnten nicht entfernt werden: {exc}')
            return result
