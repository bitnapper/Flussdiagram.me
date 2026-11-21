"""Edit literal operational shell assignments without evaluating configuration code."""
from contextlib import contextmanager
from hashlib import sha256
import fcntl
import os
from pathlib import Path
import re
import shlex
import stat
import tempfile
import threading


# Match scripts/project-config.sh and build.sh; empty worker/runtime use script defaults.
FIELDS = [
    dict(key='PBF_REGIONS', label='Geofabrik-Extrakte', default='', placeholder='europe/dach', help='Durch Leerzeichen trennen. Pflicht, wenn PBF-Dateien nicht per --pbf-input angegeben werden.'),
    dict(key='BUILD_OUTPUT', label='Ausgabeordner', default='dist-germany'),
    dict(key='BUILD_ENGINE', label='Build-Engine', default='rust', choices=['rust', 'python']),
    dict(key='BUILD_JOBS', label='Parallele Worker', default='auto', help='auto oder positive Ganzzahl; für Rust höchstens 32.'),
    dict(key='BUILD_NATIVE_CACHE_MIB', label='Natives Speicherbudget in MiB', default='auto', help='auto oder positive MiB-Zahl; keine Begrenzung des gesamten Prozessspeichers.'),
    dict(key='BUILD_RUST_COMMAND', label='Rust-Worker', default='', placeholder='rust/catalogue-geometry/target/release/riverfahrplan-catalogue-geometry'),
    dict(key='BUILD_RUNTIME_CONFIG', label='Native Runtime-Konfiguration', default='', placeholder='config/native-runtime.json'),
    dict(key='BUILD_CATCHMENTS', label='Amtliche Einzugsgebiete', default='nlwkn', choices=['nlwkn', 'none']),
    dict(key='BUILD_CATCHMENT_JOBS', label='Worker für Einzugsgebiete', default='4'),
    dict(key='BUILD_CATCHMENT_CACHE', label='Einzugsgebiets-Cache', default='var/catchments/nlwkn-all.geojson'),
]
KEYS = {field['key'] for field in FIELDS}
ASSIGNMENT = re.compile(r'(?P<prefix>[ \t]*(?:export[ \t]+)?)(?P<key>[A-Za-z_][A-Za-z0-9_]*)=(?P<value>.*)\Z')
REGION = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*(?:/[a-z0-9]+(?:-[a-z0-9]+)*)+\Z')
LIMIT = 128 * 1024


class ConfigConflict(ValueError):
    pass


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


def effective(values):
    result = {field['key']: field['default'] for field in FIELDS}
    result.update(values)
    if 'BUILD_JOBS' not in values and result['BUILD_ENGINE'] == 'python':
        result['BUILD_JOBS'] = '14'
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
    def __init__(self, path, build_root):
        path = Path(path).absolute()
        self.path = path.parent.resolve(strict=True) / path.name
        if self.path.resolve().is_relative_to(build_root.resolve()):
            raise ValueError('Build-Konfiguration muss außerhalb des Ausgabeordners liegen')
        self.lock = threading.RLock()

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
                _, values, _, warnings = parse(raw.decode('utf-8'))
            except UnicodeDecodeError:
                raise ValueError('Build-Konfiguration muss UTF-8 verwenden') from None
            current = effective(values)
            problems = list(warnings)
            try:
                validate(current)
            except ValueError as exc:
                problems.append(str(exc))
            return dict(path=str(self.path), revision=revision, read_only=bool(warnings), warnings=problems,
                        fields=[{**field, 'value': current[field['key']], 'explicit': field['key'] in values} for field in FIELDS])

    @contextmanager
    def exclusive(self):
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

    def save(self, revision, updates):
        if not isinstance(updates, dict) or set(updates) - KEYS:
            raise ValueError('Unbekannte Build-Einstellung')
        with self.lock, self.exclusive():
            raw, current_revision, mode = self.read()
            if revision != current_revision:
                raise ConfigConflict('Konfiguration wurde zwischenzeitlich geändert. Neu laden und Änderungen erneut prüfen.')
            try:
                lines, current, positions, warnings = parse(raw.decode('utf-8'))
            except UnicodeDecodeError:
                raise ValueError('Build-Konfiguration muss UTF-8 verwenden') from None
            if warnings:
                raise ValueError('Komplexe Shell-Konfiguration kann nur im Texteditor bearbeitet werden')
            values = {**current, **updates}
            validate(effective(values))
            newline = '\r\n' if b'\r\n' in raw else '\n'
            for field in FIELDS:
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
            content = ''.join(lines).encode('utf-8')
            if len(content) > LIMIT:
                raise ValueError('Die gespeicherte Konfiguration würde zu groß werden')
            if content == raw:
                return {**self.snapshot(), 'saved': False, 'backup': None}
            backup = None
            if current_revision is not None:
                with tempfile.NamedTemporaryFile(prefix=self.path.name + '.admin-backup-', dir=self.path.parent, delete=False) as stream:
                    backup = Path(stream.name)
                    stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    os.fchmod(stream.fileno(), mode & 0o777)
                    stream.write(content); stream.flush(); os.fsync(stream.fileno())
                if self.read()[1] != current_revision:
                    raise ConfigConflict('Konfiguration während des Speicherns geändert. Neu laden.')
                os.replace(temporary, self.path)
            finally:
                if temporary:
                    temporary.unlink(missing_ok=True)
            return {**self.snapshot(), 'saved': True, 'backup': str(backup) if backup else None}
