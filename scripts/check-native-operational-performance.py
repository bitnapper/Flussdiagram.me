#!/usr/bin/env python3
"""Check Make routing or benchmark the installed Rust build on fixed input."""
import argparse
import base64
import hashlib
import importlib.util
import json
import os
import platform
from pathlib import Path
import re
import shlex
import statistics
import subprocess
import sys
import time
import zlib


BUILD_TIMESTAMP = re.compile(
    rb'(<!-- BUILD_TIME_START -->\n<p>Build-Zeitstempel \(UTC\): <time datetime=")'
    rb'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)">\2'
    rb'(</time></p>\n<!-- BUILD_TIME_END -->)'
)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    temporary.replace(path)


def public_files(output):
    private = {'build-report.json', 'build-metrics.json', 'build-metrics-details.json.gz'}
    hashes = {}
    for path in output.rglob('*'):
        if not path.is_file() or path.name.startswith('.') or path.name in private:
            continue
        name = path.relative_to(output).as_posix()
        if name == 'impressum.html':
            content = BUILD_TIMESTAMP.sub(rb'\g<1>UTC">UTC\g<3>', path.read_bytes(), count=1)
            hashes[name] = hashlib.sha256(content).hexdigest()
        else:
            hashes[name] = digest(path)
    return hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=['make', 'benchmark'], required=True)
    for key in ('source-root', 'workdir', 'worker', 'osmium', 'runtime-config',
                'reference', 'source-manifest', 'implementation-commit'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--pbf', required=True)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--repetitions', type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 32 or args.repetitions < 3:
        parser.error('jobs must be 1..32 and repetitions at least three')
    root = Path(args.source_root).resolve()
    work = Path(args.workdir).resolve(); work.mkdir()
    worker, osmium, runtime, pbf = [Path(p).resolve() for p in
                                   (args.worker, args.osmium, args.runtime_config, args.pbf)]
    reference = json.loads(Path(args.reference).read_bytes())
    manifest = json.loads(Path(args.source_manifest).read_bytes())
    expected = reference['public_site_files_sha256']
    baseline = zlib.decompress(base64.b64decode(reference['review_state']['zlib_base64']))
    bindings = {str(p): digest(p) for p in (
        worker, osmium, runtime, pbf, Path(__file__).resolve(),
        Path(args.reference).resolve(), Path(args.source_manifest).resolve())}
    import flussdiagramme
    installed_package = Path(flussdiagramme.__file__).parent
    assert pbf.stat().st_size == reference['input']['bytes']
    assert digest(pbf) == reference['input']['sha256']
    assert len(reference['river_ids']) == 28 and expected
    environment = {**os.environ, 'PYTHONPATH': ''}
    proof = dict(schema_version=1, completed=False, phase=args.phase,
                 implementation_commit=args.implementation_commit, bindings=bindings,
                 source_blobs=manifest, input=reference['input'], river_ids=reference['river_ids'],
                 bbox=reference['region_bbox'], jobs=args.jobs, runs=[], python=sys.version,
                 runtime_config=json.loads(runtime.read_bytes()),
                 installed_package=str(installed_package),
                 host=dict(platform=platform.platform(),
                           cpu_affinity_count=len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None,
                           cgroup_limits={name: (Path('/sys/fs/cgroup')/name).read_text().strip()
                                          for name in ('cpu.max', 'memory.max')
                                          if (Path('/sys/fs/cgroup')/name).exists()}),
                 limits='Fixed 28-target selection, one known deferred river, full Niedersachsen input. '
                        'Fresh output cache is not a cold OS cache. Sampled summed process-tree RSS '
                        'may count shared pages more than once; 50 ms polling can miss short peaks. '
                        'No upload or real notifications; catchments disabled.')
    proof_path = work/'proof.json'

    def verify():
        for path, sha in manifest.items():
            b = (root/path).read_bytes()
            assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest() == sha, path
        assert all(digest(p) == sha for p, sha in bindings.items())
        for path in (root/'src/flussdiagramme').rglob('*.py'):
            installed = installed_package/path.relative_to(root/'src/flussdiagramme')
            assert installed.read_bytes() == path.read_bytes(), str(installed)

    common = ['--pbf-input', str(pbf), '--osmium-command', str(osmium),
              '--jobs', str(args.jobs), '--layout-preset', 'metro', '--region-bbox',
              ','.join(map(str, reference['region_bbox'])), '--fail-on-render-error']
    for identity in reference['river_ids']:
        common += ['--wikidata-id', identity]
    native = ['--build-engine', 'rust', '--rust-command', str(worker),
              '--runtime-config', str(runtime), '--native-cache-mib', '6144']
    module = importlib.util.spec_from_file_location('rss_sampler', root/'scripts/benchmark-catalogue-pbf.py')
    sampler = importlib.util.module_from_spec(module); module.loader.exec_module(sampler)

    def execute(name, command, output, incremental, measure=False):
        verify(); print('starting', name, flush=True)
        pid_path = work/(name+'.pid')
        if measure:
            wrapper = ('import os,sys;from pathlib import Path;'
                       'Path(sys.argv[1]).write_text(Path("/proc/self/stat").read_text().split(" ",1)[0]);'
                       'os.execv(sys.argv[2],sys.argv[2:])')
            command = [sys.executable, '-c', wrapper, str(pid_path), *command]
        started = time.perf_counter(); peak = samples = 0
        with (work/(name+'.stdout')).open('w') as stdout, (work/(name+'.stderr')).open('w') as stderr:
            process = subprocess.Popen(command, cwd=root if args.phase == 'make' else work,
                                       env=environment, stdout=stdout, stderr=stderr)
            while process.poll() is None:
                if measure and pid_path.exists():
                    snapshot = sampler.process_tree_rss(int(pid_path.read_text()))
                    if snapshot:
                        samples += 1; peak = max(peak, sum(snapshot.values()))
                try:
                    process.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    pass
        seconds = time.perf_counter() - started
        row = dict(name=name, engine='rust', incremental=incremental, command=command,
                   exit_code=process.returncode, seconds=seconds,
                   sampled_peak_tree_rss_bytes=peak if measure else None, samples=samples)
        proof['runs'].append(row); save(proof_path, proof)
        assert process.returncode == 0, (name, (work/(name+'.stderr')).read_text()[-3000:])
        report_path = output/'build-report.json'; report = json.loads(report_path.read_bytes())
        row['report_sha256'] = digest(report_path); row['summary'] = report['summary']
        summary = report['summary']
        assert summary['requested_rivers'] == 28 and summary['rendered_rivers'] == 27
        assert summary['failed_rivers'] == 0
        statuses = {(r.get('river_id') or r.get('wikidata_id')): r['status'] for r in report['rivers']}
        assert statuses == {i: 'deferred' if i == 'Q258109' else 'ok' for i in reference['river_ids']}
        reused = report.get('cache', {}).get('reused', summary.get('reused_rivers', 0))
        assert reused == (27 if incremental else 0)
        row['reused'] = reused
        actual = public_files(output/'site')
        row['public_files'] = len(actual)
        row['file_mismatches'] = sorted(k for k in set(actual) | set(expected) if actual.get(k) != expected.get(k))
        row['public_snapshot_sha256'] = hashlib.sha256(json.dumps(actual, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        (work/(name+'-report.json')).write_bytes(report_path.read_bytes())
        save(proof_path, proof)
        assert not row['file_mismatches'], row['file_mismatches'][:20]
        assert (output.parent/(output.name+'-review-state.json')).read_bytes() == baseline
        if measure:
            assert samples > 0 and peak > 0
        verify(); row['accepted'] = True; save(proof_path, proof)
        print('accepted', name, round(seconds, 3), 'seconds', peak, 'RSS bytes', flush=True)

    if args.phase == 'make':
        output = root/'dist-native-make-check'; output.mkdir()
        (output/'build-report.json').write_text('{}'); (output/'cleanup-marker').write_text('old')
        (output.parent/(output.name+'-review-state.json')).write_bytes(baseline)
        commands = work/'commands'; commands.mkdir()
        notify = commands/'apprise'
        notify.write_text('#!'+sys.executable+'\nimport json,sys\nfrom pathlib import Path\n'
                          'with Path('+repr(str(work/'notifications.jsonl'))+').open("a") as f:'
                          'f.write(json.dumps(sys.argv[1:])+"\\n")\n')
        notify.chmod(0o755)
        environment['PATH'] = str(commands)+os.pathsep+str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH']
        config = work/'build.conf'
        config.write_text('BUILD_ENGINE=rust\nBUILD_OUTPUT=dist-native-make-check\nBUILD_CATCHMENTS=none\n'
                          + 'BUILD_JOBS='+str(args.jobs)+'\nBUILD_RUST_COMMAND='+shlex.quote(str(worker))
                          + '\nBUILD_RUNTIME_CONFIG='+shlex.quote(str(runtime))+'\n')
        for incremental in (False, True):
            target = 'incremental' if incremental else 'build'
            execute(target, ['make', target, 'CONFIG='+str(config),
                             'ARGS='+shlex.join(common+['--native-cache-mib', '6144'])],
                    output, incremental)
            assert not (output/'cleanup-marker').exists()
            notifications = [json.loads(line) for line in (work/'notifications.jsonl').read_text().splitlines()]
            last = notifications[-1]
            assert last[last.index('--title')+1] == 'Build erfolgreich'
            expected_message = '0 neu gebaut, 27 wiederverwendet' if incremental else '27 neu gebaut, 0 wiederverwendet'
            assert expected_message in last[last.index('--body')+1]
        proof['notifications'] = notifications
    else:
        for repeat in range(args.repetitions):
            output = work/f'{repeat+1}-rust'
            (output.parent/(output.name+'-review-state.json')).write_bytes(baseline)
            for incremental in (False, True):
                mode = 'incremental' if incremental else 'fresh'
                command = [sys.executable, '-m', 'flussdiagramme.regional_cli', *common,
                           '--output', str(output), *native,
                           *(['--incremental'] if incremental else [])]
                execute(f'{output.name}-{mode}', command, output, incremental, measure=True)
        proof['medians'] = {'rust': {mode: {
            key: statistics.median(r[key] for r in proof['runs'] if r['incremental'] == incremental)
            for key in ('seconds', 'sampled_peak_tree_rss_bytes')}
            for mode, incremental in [('fresh', False), ('incremental', True)]}}
    proof['completed'] = True; save(proof_path, proof)


if __name__ == '__main__':
    main()
