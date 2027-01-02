"""Console-only native build presentation; no geometry copies or extra workers."""
import heapq
import math
import re
import time


FAILURE_LABELS = {
    'incomplete_extract': 'Unvollständiger Datenausschnitt',
    'unsupported_waterway': 'Nicht unterstützter Gewässertyp',
    'processing_error': 'Verarbeitungsfehler',
}


class Progress:
    def __init__(self, quiet=False, verbose=False, clock=time.monotonic):
        self.quiet, self.verbose, self.clock = quiet, verbose, clock
        self.last_progress = None

    def line(self, line):
        if self.quiet:
            return None
        if self.verbose:
            return line
        if re.search(r'\b(error|failed|failure|warning|panic|fehler|warnung)\b', line, re.IGNORECASE):
            return line
        if line.startswith('Rust: processed '):
            now = self.clock()
            match = re.search(r'processed (\d+)/(\d+)', line)
            complete = match and match[1] == match[2]
            if self.last_progress is None or complete or now - self.last_progress >= 60:
                self.last_progress = now
                return line.split('; elapsed', 1)[0] + '\n'
            return None
        for prefix in ('Rust: PBF import started', 'Rust: selected ',
                       'Rust: preparing regional index',
                       'Rust: structural QA completed',
                       'Rust: importing boundary data',
                       'Rust: river processing complete'):
            if line.startswith(prefix):
                return line.split(';', 1)[0].rstrip() + '\n'
        # Suppress only known diagnostic records. Unknown messages and errors survive.
        diagnostics = ('Rust: runtime ', 'Rust: isolated ', 'Rust: finalization ',
                       'Rust: Rust process:', 'Rust: PBF import completed',
                       'Rust: regional index ready', 'Rust: model configuration prepared',
                       'Rust: area index ready', 'Rust: timing interval ', 'Rust: memory trace ',
                       'Rust: waterbody publication timing ')
        return None if line.startswith(diagnostics) else line


def seconds(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


def river_seconds(row):
    if row.get('cache_status') == 'reused' or row.get('status') not in ('ok', 'error'):
        return None
    phases = row.get('phase_seconds', {})
    # Publication includes these subphases; do not count them twice.
    nested = {'river_json', 'svg', 'files_and_hashes', 'area_enrichment'} if 'publication' in phases else set()
    values = [seconds(v) for k, v in phases.items() if k not in nested]
    valid = [v for v in values if v is not None]
    return sum(valid) if valid else None


def overview(report):
    summary, cache = report.get('summary', {}), report.get('cache', {})
    reused = cache.get('reused', 0)
    rebuilt = cache.get('rebuilt', max(0, summary.get('rendered', 0) - reused))
    yield (f"Flüsse: {summary.get('requested', 0)} verarbeitet; "
           f"{rebuilt} neu gerendert, {reused} wiederverwendet, "
           f"{summary.get('failed', 0)} Fehler, {summary.get('deferred', 0)} zurückgestellt, "
           f"{summary.get('review_required', 0)} erneut prüfen")
    skipped = [
        f'{label} ({summary[key]})'
        for key, label in (
            ('skipped_incomplete_extract', 'Unvollständiger Datenausschnitt'),
            ('skipped_standing_water', 'Stehendes Gewässer'),
            ('skipped_water_supply', 'Wasserversorgungsleitung'),
        ) if summary.get(key)
    ]
    if skipped:
        yield 'Bei der Flussauswahl übersprungen: ' + ', '.join(skipped)
    counts = report.get('failure_counts') or {}
    if counts:
        yield 'Fehler nach Ursache: ' + ', '.join(
            f'{label} ({counts.get(key, 0)})' for key, label in FAILURE_LABELS.items())
    cleanup = report.get('cleanup')
    if cleanup:
        yield (f"Fluss-Cache: {cleanup['removed']} Verzeichnisse entfernt, "
               f"{cleanup['freed_bytes'] / 1024:.1f} KiB freigegeben, "
               f"{cleanup['skipped']} ungeprüfte oder veränderte Verzeichnisse behalten")
    if 'areas_rechecked' in cache or 'area_models_updated' in cache:
        yield (f"Gebietsprüfung im Cache: {cache.get('areas_rechecked', 0)} erneut geprüft, "
               f"{cache.get('area_models_updated', 0)} Modelle aktualisiert")
    water = report.get('waterbodies') or {}
    yield f"Stehende Gewässer: {water.get('count', 0)}; Status: {water.get('cache_status', 'nicht aktiviert')}"


def problems(report):
    """Bound console diagnostics without copying the report or hiding its counts."""
    labels = {'error': 'Fehler', 'deferred': 'zurückgestellt',
              'review_required': 'erneut prüfen'}
    def text(value, limit=400):
        # Names and messages can contain OSM text; keep one printable line.
        line = ' '.join(''.join(c if c.isprintable() else ' ' for c in str(value)).split())
        return line if len(line) <= limit else line[:limit - 1] + '…'
    count = 0
    for row in report.get('rivers') or []:
        status = row.get('status')
        if status not in labels:
            continue
        count += 1
        if count == 1:
            yield 'Fehler und zurückgestellte Flüsse:'
        if count > 20:
            continue
        identity = text(row.get('river_id', '?'), 80)
        name = text(row.get('name') or (row.get('facts') or {}).get('name') or identity, 120)
        error = row.get('error')
        phase = error.get('phase') if isinstance(error, dict) else None
        message = (error.get('message') if isinstance(error, dict) else error)
        message = message or row.get('message') or row.get('reason') or 'keine Begründung im Bericht'
        label = labels[status]
        if status == 'error' and isinstance(error, dict):
            label = FAILURE_LABELS.get(error.get('category'), label)
        if phase:
            label += f', {text(phase, 80)}'
        title = identity if name == identity else f'{identity} – {name}'
        yield f'  {title} ({label}): {text(message)}'
    if count > 20:
        yield f'  … {count - 20} weitere Einträge; Details in build-report.json.'


def completion(report, elapsed, output, *, stats=False):
    yield 'Build-Abschluss:'
    yield from overview(report)
    yield from problems(report)
    yield f'Website: {output}/site'
    if stats:
        yield from statistics(report, elapsed, include_overview=False)
    else:
        yield from cache_checks(report)
        yield f'Nativer Build: {elapsed:.2f} s'


def cache_checks(report):
    """Current-run cache subphases, nested within review_cache wall time."""
    labels = {'review': 'Review-Prüfung', 'selection': 'Gewässerauswahl',
              'fingerprint': 'Quell-Fingerprint', 'checkpoint': 'Checkpoint-Prüfung',
              'artifacts': 'Datei-Hashes und Dateiprüfung'}
    phases = report.get('live_timings', {}).get('cache_check_seconds', {})
    measured = [(label, seconds(phases.get(key))) for key, label in labels.items()]
    measured = [(label, value) for label, value in measured if value is not None]
    if measured:
        yield 'Cacheprüfung (Unterabschnitte von review_cache, nicht zusätzlich addieren):'
        for label, value in measured:
            yield f'  {label}: {value:.2f} s'


def statistics(report, elapsed, *, include_overview=True):
    yield f'Build-Statistik: Nativer Build {elapsed:.2f} s (inkl. Reportübernahme; ohne GKZ-Import)'
    if include_overview:
        yield from overview(report)
        yield from problems(report)
    yield 'Abschnitte (Wandzeit; Unterabschnitte nicht zur Gesamtlaufzeit addieren):'
    labels = {'import_seconds':'PBF-Import', 'index_seconds':'Regionalindex',
              'structural_qa_seconds':'Strukturelle QA', 'area_index_seconds':'Gebietsindex',
              'area_source_seconds':'Grenzdatenimport und Fingerprint',
              'area_geos_seconds':'GEOS-Gebietsindex',
              'model_process_seconds':'Modellprozess insgesamt',
              'finalization_seconds':'Finalisierung insgesamt',
              'finalization_import_seconds':'PBF-Import der Finalisierung'}
    for key, label in labels.items():
        value = seconds(report.get('timings', {}).get(key))
        if value is not None:
            yield f'  {label}: {value:.2f} s'
    for key, label in (('waterbodies', 'Stehende Gewässer'), ('publication', 'Website und Katalog')):
        value = seconds((report.get(key) or {}).get('phase_seconds', {}).get('total'))
        if value is not None:
            yield f'  {label}: {value:.2f} s'
    live = report.get('live_timings', {})
    for key, value in sorted(live.get('wall_seconds', {}).items()):
        if seconds(value) is not None:
            yield f'  {key}: {value:.2f} s'
    yield from cache_checks(report)
    phases = [(key, value) for key, value in sorted(live.get('job_phase_seconds', {}).items())
              if seconds(value) is not None and value > 0]
    if phases:
        yield 'Modellphasen (Worker-Zeitsummen; parallel überlappend, keine CPU-Zeiten):'
        for key, value in phases:
            yield f'  {key}: {value:.2f} s'
    def measured():
        for row in report.get('rivers') or []:
            value = river_seconds(row)
            if value is not None:
                yield value, str(row.get('river_id', '')), row
    top = heapq.nsmallest(10, measured(), key=lambda item: (-item[0], item[1]))
    if top:
        yield 'Langsamste Flüsse dieses Laufs (gemessene Phasensumme, ohne Cache-Treffer):'
    for value, identity, row in top:
        name = row.get('name') or (row.get('facts') or {}).get('name') or identity
        yield f"  {identity} – {name}: {value:.2f} s ({row.get('status')})"


def with_catchments(argv):
    """Defer the compact native summary until the external GKZ step has ended."""
    import os
    import subprocess
    import tempfile
    import sys
    from pathlib import Path
    if len(argv) < 5 or argv[3] != '--':
        raise ValueError('Expected OUTPUT CACHE JOBS -- COMMAND ...')
    from . import catchment_cache
    output, cache, jobs = argv[:3]
    root = Path(output)
    previous = catchment_cache.native_stamp(root)
    started = time.monotonic()
    # The CLI writes only its small formatted summary here. Never load the
    # potentially huge build-report a second time or replay an old summary.
    with tempfile.TemporaryDirectory(prefix='flussdiagramme-summary-') as temporary:
        summary = Path(temporary)/'summary.txt'
        env = {**os.environ, 'FLUSSDIAGRAMME_BUILD_SUMMARY': str(summary)}
        try:
            native_status = subprocess.run(argv[4:], env=env).returncode
        except OSError as error:
            print(f'Fehler beim Start des nativen Builds: {error}', file=sys.stderr, flush=True)
            native_status = 127
        catchments_started = None
        if native_status == 0 and not summary.is_file():
            print('Fehler: Der native Build hat keine Abschlussübersicht geliefert.', file=sys.stderr, flush=True)
            native_status = 1
        status = native_status
        if native_status == 0:
            catchments_started = time.monotonic()
            command = ['flussdiagramme-catchments', '--output', str(Path(output)/'site'),
                       '--all', '--catchment-de', '--cache', cache, '--jobs', jobs]
            if '--quiet' in argv[4:]:
                command.append('--quiet')
            elif '-v' in argv[4:] or '--verbose' in argv[4:]:
                command.append('--verbose')
            key = catchment_cache.inputs(root, cache, previous)
            if '--incremental' in argv[4:] and catchment_cache.reusable(root, key):
                print('GKZ-Import: unveränderte Einzugsgebiete und Berichte wiederverwendet.', flush=True)
            else:
                try:
                    status = subprocess.run(command).returncode
                except OSError as error:
                    print(f'Fehler beim Start des GKZ-Imports: {error}', file=sys.stderr, flush=True)
                    status = 127
                if status == 0:
                    catchment_cache.save(root, cache, previous, key)
        finished = time.monotonic()
        if summary.is_file():
            print(summary.read_text(encoding='utf-8'), end='', flush=True)
        if catchments_started is not None:
            print(f'GKZ-Import: {finished - catchments_started:.2f} s; Exitstatus: {status}', flush=True)
            print(f'Gesamtlaufzeit einschließlich GKZ-Import: {finished - started:.2f} s', flush=True)
        else:
            print(f'GKZ-Import: nicht gestartet; nativer Exitstatus: {native_status}', flush=True)
            print(f'Gesamtlaufzeit: {finished - started:.2f} s', flush=True)
        return status if status >= 0 else 128 - status


if __name__ == '__main__':
    import sys
    raise SystemExit(with_catchments(sys.argv[1:]))

