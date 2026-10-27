"""Console-only native build presentation; no geometry copies or extra workers."""
import heapq
import math
import re
import time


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
                       'Rust: area index ready', 'Rust: timing interval ', 'Rust: memory trace ')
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


def statistics(report, elapsed):
    yield f'Build-Statistik: Gesamtlaufzeit {elapsed:.2f} s (nativer Build inkl. Reportübernahme; ohne nachgelagerten GKZ-Import)'
    summary, cache = report.get('summary', {}), report.get('cache', {})
    yield (f"Flüsse: {summary.get('requested', 0)} verarbeitet; "
           f"{cache.get('rebuilt', 0)} neu gerendert, {cache.get('reused', 0)} wiederverwendet, "
           f"{summary.get('failed', 0)} Fehler, {summary.get('deferred', 0)} zurückgestellt, "
           f"{summary.get('review_required', 0)} erneut prüfen")
    water = report.get('waterbodies') or {}
    yield f"Stehende Gewässer: {water.get('count', 0)}; Status: {water.get('cache_status', 'nicht aktiviert')}"
    yield 'Abschnitte (Wandzeit; Unterabschnitte nicht zur Gesamtlaufzeit addieren):'
    labels = {'import_seconds':'PBF-Import', 'index_seconds':'Regionalindex',
              'structural_qa_seconds':'Strukturelle QA', 'area_index_seconds':'Gebietsindex',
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
    yield 'Modellphasen (Worker-Zeitsummen; parallel überlappend, keine CPU-Zeiten):'
    for key, value in sorted(live.get('job_phase_seconds', {}).items()):
        if seconds(value) is not None:
            yield f'  {key}: {value:.2f} s'
    yield 'Langsamste Flüsse dieses Laufs (gemessene Phasensumme, ohne Cache-Treffer):'
    def measured():
        for row in report.get('rivers') or []:
            value = river_seconds(row)
            if value is not None:
                yield value, str(row.get('river_id', '')), row
    top = heapq.nsmallest(10, measured(), key=lambda item: (-item[0], item[1]))
    for value, identity, row in top:
        name = row.get('name') or (row.get('facts') or {}).get('name') or identity
        yield f"  {identity} – {name}: {value:.2f} s ({row.get('status')})"
    if not top:
        yield '  Keine neu gemessenen Flüsse.'


def with_catchments(argv):
    """Time the optional external GKZ step as well as the complete command."""
    import subprocess
    from pathlib import Path
    if len(argv) < 5 or argv[3] != '--':
        raise ValueError('Expected OUTPUT CACHE JOBS -- COMMAND ...')
    output, cache, jobs = argv[:3]
    started = time.monotonic()
    result = subprocess.run(argv[4:])
    if result.returncode:
        return result.returncode if result.returncode > 0 else 128 - result.returncode
    catchments_started = time.monotonic()
    result = subprocess.run(['riverfahrplan-catchments', '--output', str(Path(output)/'site'),
                             '--all', '--nlwkn', '--cache', cache, '--jobs', jobs])
    finished = time.monotonic()
    print(f'GKZ-Import: {finished - catchments_started:.2f} s; Exitstatus: {result.returncode}', flush=True)
    print(f'Gesamtlaufzeit einschließlich GKZ-Import: {finished - started:.2f} s', flush=True)
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


if __name__ == '__main__':
    import sys
    raise SystemExit(with_catchments(sys.argv[1:]))
