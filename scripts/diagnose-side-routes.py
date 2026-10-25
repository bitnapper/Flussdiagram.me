#!/usr/bin/env python3
"""Select expensive DACH targets and compare side-route preparation in fresh workers."""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import statistics
import sys
import threading
import time


class Reader:
    """Bounded scanner: retain one river row, skip other large report sections."""
    def __init__(self, stream):
        self.stream, self.buffer, self.index = stream, '', 0

    def peek(self):
        if self.index == len(self.buffer):
            self.buffer, self.index = self.stream.read(65536), 0
        return self.buffer[self.index:self.index+1]

    def pop(self):
        char = self.peek()
        if char:
            self.index += 1
        return char

    def space(self):
        while self.peek() and self.peek().isspace():
            self.pop()

    def expect(self, char):
        self.space()
        if self.pop() != char:
            raise ValueError(f'expected {char!r} in report')

    def value(self, keep=True):
        self.space()
        chars, stack, quoted, escaped = [], [], False, False
        while True:
            char = self.peek()
            if not char:
                if stack or quoted or not chars and keep:
                    raise ValueError('truncated report')
                break
            if not stack and not quoted and char in ',]}':
                break
            char = self.pop()
            if keep:
                chars.append(char)
                if len(chars) > 16*1024*1024:
                    raise ValueError('single report value exceeds 16 MiB')
            if quoted:
                if escaped:
                    escaped = False
                elif char == '\\':
                    escaped = True
                elif char == '"':
                    quoted = False
                    if not stack:
                        break
            elif char == '"':
                quoted = True
            elif char in '[{':
                stack.append(']' if char == '[' else '}')
            elif char in ']}':
                if not stack or stack.pop() != char:
                    raise ValueError('unbalanced report')
                if not stack:
                    break
        return json.loads(''.join(chars)) if keep else None


def report_rows(path, metadata):
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8') as stream:
        reader = Reader(stream)
        reader.expect('{')
        found = False
        while True:
            reader.space()
            if reader.peek() == '}':
                reader.pop()
                break
            key = reader.value()
            reader.expect(':')
            if key == 'rivers':
                if found:
                    raise ValueError('duplicate rivers array')
                found = True
                reader.expect('[')
                reader.space()
                if reader.peek() != ']':
                    while True:
                        yield reader.value()
                        reader.space()
                        if reader.peek() == ']':
                            break
                        reader.expect(',')
                reader.expect(']')
            else:
                keep = key in {'schema_version', 'completed', 'runtime', 'dataset_counts'}
                value = reader.value(keep)
                if keep:
                    metadata[key] = value
            reader.space()
            if reader.peek() == '}':
                reader.pop()
                break
            reader.expect(',')
        reader.space()
        if reader.peek() or not found:
            raise ValueError('missing rivers array or trailing report data')


def choose(path, windows, top):
    metadata, global_rows, window_rows = {}, [], [None for _ in windows]
    count = 0
    for position, row in enumerate(report_rows(path, metadata), 1):
        count = position
        if not isinstance(row, dict):
            raise ValueError('invalid river row')
        identity = row.get('river_id')
        if not isinstance(identity, str) or not re.fullmatch(r'(Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)', identity):
            raise ValueError('invalid river identity')
        if row.get('status') != 'ok' or row.get('cache_status') == 'reused':
            continue
        phases = row.get('phase_seconds', {})
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in phases.values()):
            raise ValueError('invalid phase duration')
        side = phases.get('side_networks')
        if side is None:
            continue
        item = dict(river_id=identity, position=position, side_seconds=side,
                    summed_phase_seconds=math.fsum(phases.values()))
        global_rows.append(item)
        global_rows.sort(key=lambda r: (-r['side_seconds'], r['river_id']))
        del global_rows[top:]
        for i, (low, high) in enumerate(windows):
            if low <= position <= high and (window_rows[i] is None or
                    item['summed_phase_seconds'] > window_rows[i]['summed_phase_seconds']):
                window_rows[i] = item
    if metadata.get('schema_version') != 127 or metadata.get('completed') is not True:
        raise ValueError('requires a completed schema-127 native build report')
    selected = {}
    for i, item in enumerate(window_rows):
        if item:
            selected.setdefault(item['river_id'], dict(item, reasons=[]))['reasons'].append(f'largest summed phase time in positions {windows[i]}')
    for item in global_rows:
        selected.setdefault(item['river_id'], dict(item, reasons=[]))['reasons'].append('global side_networks ranking')
    if not selected:
        raise ValueError('no freshly measured successful side_networks jobs in report')
    return dict(schema_version=1, source=metadata, report_rows=count, windows=windows,
                missing_windows=[windows[i] for i, row in enumerate(window_rows) if row is None],
                rivers=list(selected.values()))


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')
    temporary.replace(path)


def memory(pid):
    try:
        fields = {}
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            key, _, value = line.partition(':')
            if key in ('VmRSS', 'VmHWM', 'VmSwap'):
                fields[key+'_mib'] = int(value.split()[0])/1024
        stat = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        fields['major_faults'] = int(stat[9])
        return fields
    except (OSError, ValueError, IndexError):
        return {}


class Monitor:
    def __init__(self, pid):
        self.pid, self.stop = pid, threading.Event()

    def __enter__(self):
        self.before = memory(self.pid)
        self.maximum = dict(self.before)
        def poll():
            while not self.stop.wait(.02):
                for key, value in memory(self.pid).items():
                    self.maximum[key] = max(self.maximum.get(key, value), value)
        self.thread = threading.Thread(target=poll, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stop.set()
        self.thread.join()
        self.after = memory(self.pid)
        for key, value in self.after.items():
            self.maximum[key] = max(self.maximum.get(key, value), value)

    def result(self):
        return dict(before=self.before, after=self.after, sampled_max=self.maximum,
                    scope='Rust worker only; 20ms samples; VmHWM includes import/prefix; not total machine RAM')


def state_hash(session, key):
    value = session.get(key)
    h = hashlib.sha256()
    for chunk in json.JSONEncoder(sort_keys=True, separators=(',', ':'), allow_nan=False).iterencode(value):
        h.update(chunk.encode())
    return h.hexdigest()


def trial(worker, subset, identity, reuse, budget, timeout):
    from riverfahrplan.worker_session import RustWorkerSession, model_configuration
    with RustWorkerSession(worker, cache_limit_bytes=budget) as session:
        session.import_subset_file('data', subset, timeout=timeout)
        session.dataset_model_start('data', identity, save_as='prefix', timeout=timeout)
        for stage in ('features', 'connections', 'transfers'):
            getattr(session, 'dataset_model_'+stage)('data', 'prefix', save_as='prefix', timeout=timeout)
        prefix = state_hash(session, 'prefix')
        config = model_configuration('side_networks')
        config['reuse_routes'] = reuse
        with Monitor(session.process.pid) as monitor:
            start = time.perf_counter()
            session.operation(dict(op='dataset_model_side_networks', key='data', model_key='prefix',
                                   save_as='prefix', configuration=config), timeout=timeout)
            elapsed = time.perf_counter()-start
        side = state_hash(session, 'prefix')
        for stage in ('branches', 'finalize'):
            getattr(session, 'dataset_model_'+stage)('data', 'prefix', save_as='prefix', timeout=timeout)
        final = state_hash(session, 'prefix')
    return dict(reuse_routes=reuse, worker_pid=session.process.pid, seconds=elapsed, memory=monitor.result(),
                prefix_sha256=prefix, side_sha256=side, final_sha256=final)


def run(args):
    from riverfahrplan.worker_session import RustWorkerSession
    selection = json.loads(args.selection.read_text())
    ids = [r['river_id'] for r in selection['rivers']]
    if not ids or len(ids) != len(set(ids)) or any(not re.fullmatch(r'(Q[0-9A-Za-z_-]+|[RW][1-9][0-9]*)', i) for i in ids):
        raise ValueError('invalid selection identities')
    worker = args.worker.resolve(strict=True)
    pbf = args.pbf_input.resolve(strict=True)
    osmium = shutil.which(args.osmium_command)
    if osmium is None:
        raise ValueError('osmium command not found')
    args.work_dir.mkdir(parents=True, exist_ok=False)
    report_path = args.work_dir/'comparison.json'
    inputs = {str(p): digest(p) for p in (worker, pbf, args.selection.resolve(), Path(osmium))}
    proof = dict(schema_version=1, completed=False, inputs_sha256=inputs, selection=selection,
                 python_version=sys.version, helper_sha256=digest(__file__), runs=[], scope='isolated retained river subset; no regional index/area index during timed runs; no full-build RSS claim')
    save(report_path, proof)
    budget = args.native_cache_mib*1024**2
    try:
        # Release the entire region before any timed trial. Preserve original tags/order.
        with RustWorkerSession(worker, cache_limit_bytes=budget) as session:
            imported = session.import_pbf('region', [pbf], osmium_command=osmium, preserve_tag_order=True, timeout=args.timeout)
            proof['import_ack'] = imported
            if imported.get('dataset_counts') != selection['source']['dataset_counts']:
                raise ValueError('PBF dataset counts differ from source report; use the original PBF')
            session.dataset_regional_index('region', timeout=args.timeout)
            for identity in ids:
                selected = session.dataset_regional_select('region', identity, timeout=args.timeout)
                session.dataset_subset_file('region', args.work_dir/(identity+'.json'),
                    node_ids=selected['node_ids'], way_ids=selected['way_ids'],
                    relation_ids=selected['relation_ids'], timeout=args.timeout)
        subsets = {i: digest(args.work_dir/(i+'.json')) for i in ids}
        proof['subset_sha256'] = subsets
        for identity in ids:
            expected = None
            for repeat in range(args.runs):
                for reuse in ((False, True) if repeat % 2 == 0 else (True, False)):
                    subset = args.work_dir/(identity+'.json')
                    if digest(worker) != inputs[str(worker)] or digest(subset) != subsets[identity]:
                        raise ValueError('worker/subset changed')
                    print(f'{identity}: pair {repeat+1}/{args.runs}, reuse_routes={reuse}', flush=True)
                    row = trial(worker, subset, identity, reuse, budget, args.timeout)
                    row.update(river_id=identity, pair=repeat+1)
                    hashes = tuple(row[k] for k in ('prefix_sha256', 'side_sha256', 'final_sha256'))
                    proof['runs'].append(row)
                    save(report_path, proof)
                    if expected is not None and hashes != expected:
                        raise ValueError(f'model mismatch for {identity}')
                    expected = hashes
        if any(digest(args.work_dir/(i+'.json')) != h for i, h in subsets.items()):
            raise ValueError('subset changed during comparison')
        if any(digest(p) != h for p, h in inputs.items()):
            raise ValueError('input changed during comparison')
        proof['summary'] = []
        for identity in ids:
            medians = {str(reuse): statistics.median(r['seconds'] for r in proof['runs']
                if r['river_id'] == identity and r['reuse_routes'] == reuse) for reuse in (False, True)}
            proof['summary'].append(dict(river_id=identity, median_seconds=medians,
                speedup=medians['False']/medians['True'], models_equal=True))
        proof['completed'] = True
    except BaseException as error:
        proof['error'] = str(error) or type(error).__name__
        raise
    finally:
        save(report_path, proof)
    print(report_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    select = commands.add_parser('select')
    select.add_argument('--build-report', required=True, type=Path)
    select.add_argument('--output', required=True, type=Path)
    select.add_argument('--top', type=int, default=2)
    execute = commands.add_parser('run')
    execute.add_argument('--selection', required=True, type=Path)
    execute.add_argument('--pbf-input', required=True, type=Path)
    execute.add_argument('--worker', required=True, type=Path)
    execute.add_argument('--work-dir', required=True, type=Path)
    execute.add_argument('--osmium-command', default='osmium')
    execute.add_argument('--native-cache-mib', type=int, default=18830)
    execute.add_argument('--runs', type=int, default=3)
    execute.add_argument('--timeout', type=int, default=1800)
    args = parser.parse_args(argv)
    if args.command == 'select':
        if args.top < 1 or args.top > 10:
            parser.error('--top must be in 1..10')
        value = choose(args.build_report, [(2401, 2500), (5501, 5600), (5601, 5900)], args.top)
        value['report_sha256'] = digest(args.build_report)
        with args.output.open('x') as stream:
            json.dump(value, stream, indent=2)
            stream.write('\n')
        print(json.dumps(value, indent=2))
    else:
        if min(args.native_cache_mib, args.runs, args.timeout) < 1:
            parser.error('budget, runs and timeout must be positive')
        run(args)


if __name__ == '__main__':
    main()
