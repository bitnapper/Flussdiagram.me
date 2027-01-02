import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).parents[1]


def sandbox(tmp_path, script):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copyfile(ROOT / script, repo / script)
    shutil.copyfile(ROOT / "scripts/notify-job.sh", repo / "scripts/notify-job.sh")
    shutil.copyfile(ROOT / "scripts/project-config.sh", repo / "scripts/project-config.sh")
    shutil.copyfile(ROOT / "scripts/upload-excludes.txt", repo / "scripts/upload-excludes.txt")
    progress = Path("src/flussdiagramme/console_progress.py")
    (repo / progress).parent.mkdir(parents=True)
    shutil.copyfile(ROOT / progress, repo / progress)
    locks = progress.with_name("build_locks.py")
    shutil.copyfile(ROOT / locks, repo / locks)
    shutil.copyfile(ROOT / "Makefile", repo / "Makefile")
    regions = ('europe/germany/hamburg europe/germany/niedersachsen '
               'europe/germany/sachsen-anhalt europe/germany/thueringen europe/germany'
               if script == 'scripts/update-pbf.sh' else 'europe/germany')
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text(f"PBF_REGIONS='{regions}'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\n")
    if script == 'scripts/build.sh':
        for name in ('__init__.py', 'seo_reuse.py', 'build_wrapper.py', 'notification_report.py'):
            helper = progress.with_name(name)
            shutil.copyfile(ROOT / helper, repo / helper)
        (repo / 'var/pbf').mkdir(parents=True)
        (repo / 'var/pbf/germany-latest.osm.pbf').write_bytes(b'fixture')
    worker=repo/'worker';worker.write_text('#!/bin/sh\nexit 0\n');worker.chmod(0o700)
    runtime=repo/'runtime.json';runtime.write_text('{}')
    with (repo/'config/build.local.conf').open('a') as stream:stream.write(f'BUILD_RUST_COMMAND={worker}\nBUILD_RUNTIME_CONFIG={runtime}\n')
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if script == 'scripts/update-pbf.sh':
        helper = Path('scripts/validate-pbf.py')
        shutil.copyfile(ROOT / helper, repo / helper)
        fake_command(bin_dir, 'osmium', """import sys
if '-e' in sys.argv:
    print('{"data":{"count":{"nodes":1}},"header":{}}')
""")
    if script == 'scripts/build.sh':
        fake_command(bin_dir, 'cargo', '''import sys
from pathlib import Path
assert sys.argv[sys.argv.index('--target')+1] == 'wasm32-unknown-unknown'
Path('wasm-built').touch()
''')
    apprise = bin_dir / "apprise"
    apprise.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTIFICATION_LOG"\n')
    apprise.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "NOTIFICATION_LOG": str(tmp_path / "notification.txt"),
           "COMMAND_LOG": str(tmp_path / "command.json")}
    env.pop('BUILD_BROWSER_DIAGRAMS', None)
    return repo, bin_dir, env


def fake_command(bin_dir, name, body):
    path = bin_dir / name
    path.write_text(f"#!{sys.executable}\n" + body)
    path.chmod(0o755)


def run(repo, script, env, *args):
    return subprocess.run(["sh", str(repo / script), *args], cwd=repo.parent,
                          env=env, capture_output=True, text=True)


def test_upload_comparison_and_update_timing_are_independent(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/upload.sh")
    (repo / "dist-germany/site/rivers").mkdir(parents=True)
    (repo / "dist-germany/site/web-index.json").write_text('{}')
    fake_command(bin_dir, 'rsync', 'import json,os,sys\nfrom pathlib import Path\nPath(os.environ["COMMAND_LOG"]).write_text(json.dumps(sys.argv[1:]))\n')
    for options in [(), ('--quick',), ('--stream',), ('--stream', '--quick')]:
        result = run(repo, 'scripts/upload.sh', env, '--transfer', '--dry-run', *options)
        assert result.returncode == 0, result.stderr
        args = json.loads(Path(env['COMMAND_LOG']).read_text())
        assert ('--checksum' in args) == ('--quick' not in options)
        assert ('--delay-updates' in args) == ('--stream' not in options)
        assert {'--omit-dir-times', '--delete-delay', '--dry-run', '--stats'} <= set(args)
        assert {'--exclude=/manifest.json', '--exclude=/catalogue.geojson'} <= set(args)
        assert '--inplace' not in args
        assert args[-1] == 'burnus.net:/jails/flussdiagramme/usr/local/www/'


def test_upload_reports_missing_build_without_starting_rsync(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/upload.sh")
    fake_command(bin_dir, "rsync", 'raise RuntimeError("must not be called")\n')
    result = run(repo, "scripts/upload.sh", env)
    assert result.returncode == 1
    assert "keinen vorbereiteten Build" in result.stdout
    assert "Upload fehlgeschlagen" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_upload_forwards_dry_run_and_keeps_existing_destination(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/upload.sh")
    (repo / "dist-germany/site/rivers").mkdir(parents=True)
    (repo / "dist-germany/site/web-index.json").write_text('{}')
    fake_command(bin_dir, "rsync", "import json,os,sys\nfrom pathlib import Path\nPath(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))\n")
    result = run(repo, "scripts/upload.sh", env, "--dry-run")
    assert result.returncode == 0
    args=json.loads(Path(env['COMMAND_LOG']).read_text())
    assert args[-2]=='./dist-germany/site/'
    assert args[-1]=='burnus.net:/jails/flussdiagramme/usr/local/www/'
    assert all(flag in args for flag in ['--delay-updates','--delete-delay','--dry-run','--stats','--exclude=.render-state.json'])
    assert '--checksum' in args and '--info=progress2' not in args
    for options in ((), ('--quick',), ('--non-interactive',)):
        result = run(repo, "scripts/upload.sh", env, *options)
        assert result.returncode == 0, result.stdout + result.stderr
        args = json.loads(Path(env['COMMAND_LOG']).read_text())
        assert {'--info=progress2', '--info=flist2', '--outbuf=N'} <= set(args)
        assert ('--checksum' in args) == ('--quick' not in options)
        assert '--dry-run' not in args
        assert ('BatchMode=yes' in args[args.index('-e') + 1]) == ('--non-interactive' in options)
    assert 'Upload erfolgreich' in Path(env['NOTIFICATION_LOG']).read_text()


def test_failed_pbf_download_keeps_previous_file_and_cleans_partial(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/update-pbf.sh")
    pbf_dir = repo / "var/pbf"
    pbf_dir.mkdir(parents=True)
    original = pbf_dir / "hamburg-latest.osm.pbf"
    original.write_bytes(b"previous data")
    validator = original.with_name(original.name + ".http-headers")
    validator.write_text('HTTP/2 200\nETag: "old"\n')
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
assert '--fail' in sys.argv
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'partial download')
sys.exit(22)
''')
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 22
    assert original.read_bytes() == b"previous data"
    assert '"old"' in validator.read_text()
    assert not list(pbf_dir.glob("*.part.*"))
    assert "PBF-Update fehlgeschlagen" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_successful_pbf_update_promotes_all_downloads(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/update-pbf.sh")
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'new data')
Path(sys.argv[sys.argv.index('--dump-header')+1]).write_text('HTTP/1.1 200 OK\\r\\nETag: \"v1\"\\r\\n')
print('200', end='')
''')
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0
    assert len(list((repo / "var/pbf").glob("*.osm.pbf"))) == 5
    assert not list((repo / "var/pbf").glob("*.part.*"))
    assert "PBF-Update erfolgreich" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_build_incremental_is_explicit_and_summary_is_reported(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/build.sh")
    fake_command(bin_dir, "flussdiagramme-regional-build", '''import json,os,sys
from pathlib import Path
Path(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))
output = Path(sys.argv[max(i for i,a in enumerate(sys.argv) if a == '--output')+1])
output.mkdir(exist_ok=True)
(output / 'build-report.json').write_text(json.dumps({'summary': {
    'rendered_rivers': 4, 'failed_rivers': 0, 'requested_rivers': 4}}))
''')
    result = run(repo, "scripts/build.sh", env)
    assert result.returncode == 0
    assert "--incremental" not in json.loads(Path(env["COMMAND_LOG"]).read_text())
    assert "4 neu gebaut, 0 wiederverwendet" in Path(env["NOTIFICATION_LOG"]).read_text()
    result = run(repo, "scripts/build.sh", env, "--incremental")
    assert result.returncode == 0
    assert "--incremental" in json.loads(Path(env["COMMAND_LOG"]).read_text())
    result = run(repo, "scripts/build.sh", env, "--output", "dist-other")
    assert result.returncode == 0
    assert (repo / "dist-other/build-report.json").is_file()
    assert "Build erfolgreich" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_upload_preserves_rsync_failure_in_notification(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/upload.sh')
    (repo / 'dist-harz/rivers').mkdir(parents=True)
    (repo / 'dist-harz/web-index.json').write_text(json.dumps({'schema_version':1,'rivers':[],'tiles':[]}))
    (repo / 'dist-harz/index.html').write_text('site')
    fake_command(bin_dir, 'rsync', 'import sys\nsys.exit(7)\n')
    result = run(repo, 'scripts/upload.sh', env, '--source', 'dist-harz')
    assert result.returncode == 7
    assert 'Upload fehlgeschlagen (Exit 7)' in Path(env['NOTIFICATION_LOG']).read_text()



def without_pyosmium(bin_dir, env):
    """Isolate conditional download tests from installed replication tools."""
    for name in ("sh", "bash", "dirname", "mktemp", "rm", "mv", "awk", "tee",
                 "python3", "date", "cat", "tail", "sed", "mkdir"):
        (bin_dir / name).symlink_to(shutil.which(name))
    env["PATH"] = str(bin_dir)


def test_conditional_pbf_download_skips_only_existing_validated_files(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    without_pyosmium(bin_dir, env)
    pbf_dir = repo / 'var/pbf'
    pbf_dir.mkdir(parents=True)
    for region in ['hamburg', 'niedersachsen', 'sachsen-anhalt', 'thueringen', 'germany']:
        file = pbf_dir / f'{region}-latest.osm.pbf'
        file.write_bytes(b'previous data')
        file.with_name(file.name + '.http-headers').write_text(
            'HTTP/1.1 307 Redirect\r\nETag: "redirect"\r\n\r\n'
            'HTTP/2 200\r\nETag: "current"\r\nLast-Modified: Mon, 05 Oct 2026 18:52:57 GMT\r\n')
    # Last-Modified fallback, a legacy file without metadata, and a missing file.
    (pbf_dir / 'niedersachsen-latest.osm.pbf.http-headers').write_text(
        'HTTP/2 200\r\nLast-Modified: Mon, 05 Oct 2026 18:52:57 GMT\r\n')
    (pbf_dir / 'sachsen-anhalt-latest.osm.pbf.http-headers').unlink()
    (pbf_dir / 'thueringen-latest.osm.pbf').unlink()
    before = (pbf_dir / 'hamburg-latest.osm.pbf').stat().st_mtime_ns
    fake_command(bin_dir, 'curl', r'''import sys
from pathlib import Path
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
region = sys.argv[-1].rsplit('/',1)[-1].split('-latest')[0]
header = sys.argv[sys.argv.index('--header')+1] if '--header' in sys.argv else None
if region == 'hamburg': assert header == 'If-None-Match: "current"'
if region == 'niedersachsen': assert header == 'If-Modified-Since: Mon, 05 Oct 2026 18:52:57 GMT'
if region in ['sachsen-anhalt', 'thueringen']: assert header is None
status = 304 if region in ['hamburg', 'niedersachsen'] else 200
Path(sys.argv[sys.argv.index('--dump-header')+1]).write_text('HTTP/2 '+str(status)+'\r\nETag: "new"\r\n')
if status == 200: Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'new data')
print(status, end='')
''')
    result = run(repo, 'scripts/update-pbf.sh', env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count('Unverändert:') == 2
    assert result.stdout.count('Aktualisiert:') == 3
    assert (pbf_dir / 'hamburg-latest.osm.pbf').read_bytes() == b'previous data'
    assert (pbf_dir / 'hamburg-latest.osm.pbf').stat().st_mtime_ns == before
    assert '"current"' in (pbf_dir / 'hamburg-latest.osm.pbf.http-headers').read_text()
    assert (pbf_dir / 'germany-latest.osm.pbf').read_bytes() == b'new data'
    assert '"new"' in (pbf_dir / 'germany-latest.osm.pbf.http-headers').read_text()
    assert not list(pbf_dir.glob('*.part.*'))


def test_unexpected_or_empty_pbf_response_keeps_old_data_and_validator(tmp_path):
    for status in ['200', '304', '206']:
        case = tmp_path / status
        case.mkdir()
        repo, bin_dir, env = sandbox(case, 'scripts/update-pbf.sh')
        pbf_dir = repo / 'var/pbf'
        pbf_dir.mkdir(parents=True)
        original = pbf_dir / 'hamburg-latest.osm.pbf'
        original.write_bytes(b'previous data')
        # No validator: an unsolicited 304 must not count as success.
        fake_command(bin_dir, 'curl', f"print('{status}', end='')\n")
        result = run(repo, 'scripts/update-pbf.sh', env)
        assert result.returncode != 0
        assert original.read_bytes() == b'previous data'
        assert not list(pbf_dir.glob('*.part.*'))


def test_upload_excludes_diagnostics_before_option_terminator(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/upload.sh')
    (repo / 'dist-germany/site/rivers').mkdir(parents=True)
    (repo / 'dist-germany/site/web-index.json').write_text('{}')
    fake_command(bin_dir, 'rsync', "import json,os,sys\nfrom pathlib import Path\nPath(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))\n")
    result = run(repo, 'scripts/upload.sh', env, '--dry-run')
    assert result.returncode == 0, result.stdout + result.stderr
    args = json.loads(Path(env['COMMAND_LOG']).read_text())
    split = args.index('--')
    assert args[split+1:] == ['./dist-germany/site/', 'burnus.net:/jails/flussdiagramme/usr/local/www/']
    expected = ['.render-state.json', '/build-metrics-details.json.gz', '/build-metrics.json',
                '/build-report.json', '/catchments-audit.csv', '/catchments-official.csv',
                '/catchments-report.json', '/catchments-state.json', '/fonts/README.md',
                '/icons/README.md']
    assert all('--exclude='+path in args[:split] for path in expected)
    assert '--delete-excluded' in args[:split]
    assert '--dry-run' in args[:split]


def test_upload_filters_match_size_and_preserve_nested_indexes(tmp_path):
    rsync = shutil.which('rsync')
    if not rsync or '--info' not in subprocess.run(
            [rsync, '--help'], capture_output=True, text=True).stdout:
        pytest.skip('requires rsync with --info support')
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/upload.sh')
    site = repo / 'dist-germany/site'
    mirror = tmp_path / 'mirror'
    mirror.mkdir()
    public = ['web-index.json', 'catalogue-tiles/tile.geojson.gz',
              'rivers/Q1/river.json.gz', 'rivers/manifest.json', 'rivers/catalogue.geojson']
    indexes = ['manifest.json', 'catalogue.geojson', 'rivers/Q1/.render-state.json',
               'fonts/README.md', 'build-report.json']
    for name in public + indexes:
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_text('current')
    for name in indexes:
        (mirror / name).parent.mkdir(parents=True, exist_ok=True)
        (mirror / name).write_text('previous')

    # Capture the actual command, then replay its options with two local paths.
    fake_command(bin_dir, 'rsync', """import json, os, sys
from pathlib import Path
Path(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))
""")
    for dry_run in (True, False):
        flags = ['--dry-run'] if dry_run else []
        result = run(repo, 'scripts/upload.sh', env, '--transfer', *flags)
        assert result.returncode == 0, result.stderr
        args = json.loads(Path(env['COMMAND_LOG']).read_text())
        options = args[:args.index('--')]
        subprocess.run([rsync, *options, '--', str(site) + '/', str(mirror)], check=True)
        for name in indexes:
            assert (site / name).read_text() == 'current'
            if dry_run:
                assert (mirror / name).read_text() == 'previous'
            else:
                assert not (mirror / name).exists()
    for name in public:
        assert (mirror / name).read_text() == 'current'
    report = json.loads(subprocess.check_output(
        [sys.executable, ROOT / 'scripts/analyze-build-size.py', '--disk', '--json', site.parent]))
    mirrored = [p for p in mirror.rglob('*') if p.is_file()]
    assert report['upload']['total'] == {
        'files': len(mirrored), 'bytes': sum(p.stat().st_size for p in mirrored)}
    assert report['upload']['excluded']['files'] == len(indexes)


def test_build_cleanup_removes_stale_and_hidden_files_only_in_output(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    output = repo / 'dist-custom'
    (output / 'rivers/old').mkdir(parents=True)
    (output / 'build-report.json').write_text('{}')
    (output / '.render-state.json').write_text('old')
    (repo / 'keep.txt').write_text('keep')
    fake_command(bin_dir, 'flussdiagramme-regional-build', "import json,os\nfrom pathlib import Path\np=Path('dist-custom')\nassert list(p.iterdir()) == []\nPath(os.environ['COMMAND_LOG']).write_text('started')\n(p / 'build-report.json').write_text('{\"summary\":{\"rendered_rivers\":0,\"requested_rivers\":0,\"failed_rivers\":0}}')\n")
    result = run(repo, 'scripts/build.sh', env, '--output=dist-custom')
    assert result.returncode == 0, result.stdout + result.stderr
    assert (repo / 'keep.txt').read_text() == 'keep'
    assert Path(env['COMMAND_LOG']).read_text() == 'started'


def test_build_rejects_resume_before_cleanup_and_preserves_incremental_artifacts(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    output = repo / 'dist-germany'
    output.mkdir()
    (output / 'old.txt').write_text('keep')
    fake_command(bin_dir, 'flussdiagramme-regional-build', "from pathlib import Path\nimport json,time\nassert Path('dist-germany/old.txt').read_text() == 'keep'\nPath('dist-germany/build-report.json').write_text(json.dumps({'stamp':time.time_ns(),'summary':{'rendered_rivers':0,'requested_rivers':0,'failed_rivers':0}}))\n")
    report = output / 'build-report.json'
    report.write_text('{}')
    for flag in ['--resume', '--resume=true']:
        result = run(repo, 'scripts/build.sh', env, flag)
        assert result.returncode == 2
        assert 'make incremental' in result.stderr
        assert report.read_text() == '{}'
        assert (output / 'old.txt').read_text() == 'keep'

    result = run(repo, 'scripts/build.sh', env, '--incremental')
    assert result.returncode == 0, result.stdout + result.stderr


def test_build_cleanup_rejects_unsafe_and_unrecognized_targets(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    outside = tmp_path / 'dist-outside'
    outside.mkdir()
    (outside / 'build-report.json').write_text('{}')
    (repo / 'dist-link').symlink_to(outside, target_is_directory=True)
    (repo / 'dist-unknown').mkdir()
    (repo / 'dist-unknown/precious').write_text('keep')
    fake_command(bin_dir, 'flussdiagramme-regional-build', 'raise RuntimeError("must not start")\n')
    (repo / 'dist-safe').mkdir()
    marker = repo / 'dist-safe/build-report.json'
    marker.write_text('keep')
    for target in ['.', '/', str(outside), 'dist-link', 'dist-link/', 'dist-unknown',
                   'missing/../dist-safe']:
        result = run(repo, 'scripts/build.sh', env, '--output', target)
        assert result.returncode == 2, (target, result.stdout, result.stderr)
    assert marker.read_text() == 'keep'
    assert (outside / 'build-report.json').read_text() == '{}'
    assert (repo / 'dist-unknown/precious').read_text() == 'keep'
    assert not Path(env['COMMAND_LOG']).exists()
    assert run(repo, 'scripts/build.sh', env, '--output').returncode == 2
    assert run(repo, 'scripts/build.sh', env, '--output=').returncode == 2


def fake_download(bin_dir):
    fake_command(bin_dir, 'curl', '''import os,sys,json
from pathlib import Path
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
with Path(os.environ['COMMAND_LOG']).open('a') as stream:
    stream.write(json.dumps(sys.argv[-1])+'\\n')
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'new data')
Path(sys.argv[sys.argv.index('--dump-header')+1]).write_text('HTTP/2 200\\nETag: "new"\\n')
print('200', end='')
''')


def test_configured_germany_update_downloads_only_germany(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text("PBF_REGIONS='europe/germany'\n")
    fake_download(bin_dir)
    result = subprocess.run(['make', 'update-pbf'], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    urls = [json.loads(line) for line in Path(env['COMMAND_LOG']).read_text().splitlines()]
    assert urls == ['https://download.geofabrik.de/europe/germany-latest.osm.pbf']
    assert list((repo / 'var/pbf').glob('*.osm.pbf')) == [repo / 'var/pbf/germany-latest.osm.pbf']
    assert 'PBF-Update erfolgreich' in Path(env['NOTIFICATION_LOG']).read_text()


def test_explicit_download_selection_overrides_config_and_supports_other_countries(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    fake_download(bin_dir)
    result = run(repo, 'scripts/update-pbf.sh', env, 'europe/france', 'europe/denmark')
    assert result.returncode == 0, result.stdout + result.stderr
    urls = [json.loads(line) for line in Path(env['COMMAND_LOG']).read_text().splitlines()]
    assert urls == ['https://download.geofabrik.de/europe/france-latest.osm.pbf',
                    'https://download.geofabrik.de/europe/denmark-latest.osm.pbf']


def test_missing_configuration_uses_only_default_dach_extract(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    fake_download(bin_dir)
    (repo / 'config/build.local.conf').unlink()
    result = run(repo, 'scripts/update-pbf.sh', env)
    assert result.returncode == 0, result.stdout + result.stderr
    urls = [json.loads(line) for line in Path(env['COMMAND_LOG']).read_text().splitlines()]
    assert urls == ['https://download.geofabrik.de/europe/dach-latest.osm.pbf']


def test_empty_invalid_and_colliding_selections_never_download(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    fake_download(bin_dir)
    for regions in ['', '  ', '../germany', 'europe/germany europe/germany',
                    'asia/georgia north-america/us/georgia', 'europe/*', 'europe//germany']:
        (repo / 'config').mkdir(exist_ok=True)
        (repo / 'config/build.local.conf').write_text(f"PBF_REGIONS='{regions}'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\n")
        result = run(repo, 'scripts/update-pbf.sh', env)
        assert result.returncode == 2, (regions, result.stdout, result.stderr)
    assert not Path(env['COMMAND_LOG']).exists()


def test_missing_configured_pbf_preserves_existing_build(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    (repo / 'var/pbf/germany-latest.osm.pbf').unlink()
    output = repo / 'dist-germany'
    output.mkdir()
    (output / 'build-report.json').write_text('keep')
    fake_command(bin_dir, 'flussdiagramme-regional-build', 'raise AssertionError("must not run")\n')
    result = run(repo, 'scripts/build.sh', env)
    assert result.returncode == 2
    assert 'PBF fehlt' in result.stderr
    assert (output / 'build-report.json').read_text() == 'keep'


def test_make_build_inputs_match_update_selection_and_incremental_flag(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text("PBF_REGIONS='europe/france europe/denmark'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\nBUILD_OUTPUT='dist-europe'\nBUILD_JOBS=3\n")
    with (repo/'config/build.local.conf').open('a') as stream:stream.write(f'BUILD_RUST_COMMAND={repo/"worker"}\nBUILD_RUNTIME_CONFIG={repo/"runtime.json"}\n')
    for region in ['france', 'denmark']:
        (repo / f'var/pbf/{region}-latest.osm.pbf').write_bytes(b'fixture')
    fake_command(bin_dir, 'flussdiagramme-regional-build', '''import json,os,sys
from pathlib import Path
args=sys.argv[1:]
Path(os.environ['COMMAND_LOG']).write_text(json.dumps(args))
output=Path(args[args.index('--output')+1]);output.mkdir(exist_ok=True)
(output/'build-report.json').write_text(json.dumps({'summary':{'rendered_rivers':0,'requested_rivers':0,'failed_rivers':0}}))
''')
    fake_command(bin_dir, 'curl', 'raise AssertionError("build must not download")\n')
    fake_command(bin_dir, 'rsync', 'raise AssertionError("build must not upload")\n')
    result = subprocess.run(['make', 'incremental'], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    args = json.loads(Path(env['COMMAND_LOG']).read_text())
    assert args[args.index('--jobs')+1] == '3'
    assert args[args.index('--output')+1] == 'dist-europe'
    assert '--incremental' in args
    assert [args[i+1] for i,a in enumerate(args) if a == '--pbf-input'] == [
        'var/pbf/france-latest.osm.pbf', 'var/pbf/denmark-latest.osm.pbf']


def test_explicit_build_inputs_do_not_add_configured_germany(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    fake_command(bin_dir, 'flussdiagramme-regional-build', '''import json,os,sys
from pathlib import Path
Path(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))
Path('dist-germany').mkdir(exist_ok=True)
Path('dist-germany/build-report.json').write_text(json.dumps({'summary':{'rendered_rivers':0,'requested_rivers':0,'failed_rivers':0}}))
''')
    result = run(repo, 'scripts/build.sh', env, '--pbf-input', 'other.osm.pbf')
    assert result.returncode == 0, result.stdout + result.stderr
    args = json.loads(Path(env['COMMAND_LOG']).read_text())
    assert args.count('--pbf-input') == 1
    assert args[args.index('--pbf-input')+1] == 'other.osm.pbf'


def test_make_upload_uses_configured_output_without_build_or_update(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/upload.sh')
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text("BUILD_OUTPUT='dist-europe'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\n")
    (repo / 'dist-europe/site/rivers').mkdir(parents=True)
    (repo / 'dist-europe/site/web-index.json').write_text('{}')
    for name in ['curl', 'flussdiagramme-regional-build']:
        fake_command(bin_dir, name, 'raise AssertionError("must not run")\n')
    fake_command(bin_dir, 'rsync', "import json,os,sys\nfrom pathlib import Path\nPath(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))\n")
    result = subprocess.run(['make', 'upload', 'ARGS=--dry-run'], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    args = json.loads(Path(env['COMMAND_LOG']).read_text())
    assert args[-2] == './dist-europe/site/'
    assert '--dry-run' in args


def test_invalid_configured_jobs_or_output_does_not_cleanup(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    output = repo / 'dist-germany'
    output.mkdir()
    (output / 'build-report.json').write_text('keep')
    for settings in ["BUILD_OUTPUT=''", "BUILD_JOBS=''", "BUILD_JOBS=0", "BUILD_JOBS=invalid"]:
        (repo / 'config').mkdir(exist_ok=True)
        (repo / 'config/build.local.conf').write_text("PBF_REGIONS='europe/germany'\nBUILD_ENGINE=rust\nBUILD_CATCHMENTS=none\n" + settings + '\n')
        result = run(repo, 'scripts/build.sh', env)
        assert result.returncode == 2, (settings, result.stdout, result.stderr)
        assert (output / 'build-report.json').read_text() == 'keep'


def test_make_rejects_missing_selected_config(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/update-pbf.sh')
    fake_download(bin_dir)
    result = subprocess.run(['make', 'update-pbf', 'CONFIG=absent.conf'], cwd=repo,
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Konfiguration nicht gefunden' in result.stderr
    assert not Path(env['COMMAND_LOG']).exists()


def test_full_build_keeps_only_html_candidates_until_worker_exits(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    root = repo / 'dist-germany'
    pages = root / 'site/rivers'
    pages.mkdir(parents=True)
    (root / 'build-report.json').write_text('{}')
    (pages / 'Q1.html').write_text('saved')
    (pages / 'Q2.html').symlink_to('Q1.html')
    (pages / 'Q1').mkdir()
    (pages / 'manual.html').write_text('other')
    fake_command(bin_dir, 'flussdiagramme-regional-build', """import os
from pathlib import Path
cache = Path(os.environ['FLUSSDIAGRAMME_PREVIOUS_HTML'])
assert sorted(p.name for p in (cache / 'rivers').iterdir()) == ['Q1.html']
assert (cache / 'rivers/Q1.html').read_text() == 'saved'
assert not list(Path('dist-germany').iterdir())
Path(os.environ['COMMAND_LOG']).write_text(str(cache))
raise SystemExit(1)
""")
    result = run(repo, 'scripts/build.sh', env)
    assert result.returncode != 0
    assert not Path(Path(env['COMMAND_LOG']).read_text()).exists()


def test_browser_default_and_explicit_static_build(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    env['FLUSSDIAGRAMME_BROWSER_WASM'] = 'stale.wasm'
    fake_command(bin_dir, 'flussdiagramme-regional-build', """import os
from pathlib import Path
Path(os.environ['COMMAND_LOG']).write_text(os.environ.get('FLUSSDIAGRAMME_BROWSER_WASM', 'static'))
root = Path('dist-germany')
root.mkdir(exist_ok=True)
(root / 'build-report.json').write_text('{"summary":{"rendered_rivers":0,"failed_rivers":0,"requested_rivers":0}}')
""")
    result = run(repo, 'scripts/build.sh', env, '--incremental')
    assert result.returncode == 0, result.stderr
    assert Path(env['COMMAND_LOG']).read_text().endswith('/browser_diagrams.wasm')
    (repo / 'wasm-built').unlink()
    with (repo / 'config/build.local.conf').open('a') as config:
        config.write('BUILD_BROWSER_DIAGRAMS=0\n')
    result = run(repo, 'scripts/build.sh', env, '--incremental')
    assert result.returncode == 0, result.stderr
    assert Path(env['COMMAND_LOG']).read_text() == 'static'
    assert not (repo / 'wasm-built').exists()


def test_upload_obeys_wrapper_and_native_locks_and_holds_them_during_rsync(tmp_path):
    import fcntl
    from flussdiagramme.build_locks import build_lock_paths

    repo, bin_dir, env = sandbox(tmp_path, 'scripts/upload.sh')
    root = repo / 'dist-germany'
    (root / 'site/rivers').mkdir(parents=True)
    (root / 'site/web-index.json').write_text('{}')
    paths = build_lock_paths(root)
    fake_command(bin_dir, 'rsync', f'''import fcntl, pathlib, os
for path in {list(map(str, paths))!r}:
    with open(path, 'rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            continue
        raise AssertionError('missing lock')
pathlib.Path(os.environ['COMMAND_LOG']).touch()
''')
    for path in paths:
        with path.open('a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = run(repo, 'scripts/upload.sh', env, '--transfer', '--source', str(root), '--dry-run')
            assert result.returncode != 0 and 'gerade verwendet' in result.stderr
            assert not Path(env['COMMAND_LOG']).exists()
    result = subprocess.run(['make', 'upload', 'ARGS=--dry-run'], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0 and Path(env['COMMAND_LOG']).exists(), result.stdout


def test_setup_checks_selected_and_existing_python_before_pip(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    fake_command(bin_dir, 'old-python', """import sys
assert sys.argv[1] == '-c'
sys.version_info = (3, 9)
sys.version = '3.9.0'
exec(sys.argv[2])
""")
    old = bin_dir / 'old-python'
    for existing in (False, True):
        if existing:
            (repo / '.venv/bin').mkdir(parents=True)
            (repo / '.venv/bin/python').symlink_to(old)
        selected = sys.executable if existing else old
        result = subprocess.run(['make', 'setup', f'PYTHON={selected}'], cwd=repo, env=env,
                                capture_output=True, text=True)
        assert result.returncode != 0 and 'Python >= 3.10' in result.stderr and '3.9.0' in result.stderr
        assert 'pip install' not in result.stdout


def test_full_build_checks_each_lock_before_cleanup(tmp_path):
    import fcntl
    from flussdiagramme.build_locks import build_lock_paths

    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    root = repo / 'dist-custom'
    (root / 'site/rivers').mkdir(parents=True)
    page = root / 'site/rivers/Q1.html'
    page.write_text('published')
    report = root / 'build-report.json'
    report.write_text('{}')
    fake_command(bin_dir, 'flussdiagramme-regional-build', """import os
from pathlib import Path
Path(os.environ['COMMAND_LOG']).touch()
""")
    for path in build_lock_paths(root):
        with path.open('a+b') as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            result = run(repo, 'scripts/build.sh', env, '--output=dist-custom')
            assert result.returncode == 2 and 'gerade verwendet' in result.stderr
            assert path.stat().st_ino == os.fstat(handle.fileno()).st_ino
            assert page.read_text() == 'published'
            assert report.read_text() == '{}'
            assert not list(repo.glob('.dist-previous-html.*'))
            assert not Path(env['COMMAND_LOG']).exists()


def test_wrapper_blocks_same_output_until_backend_exits(tmp_path):
    from flussdiagramme.build_locks import build_lock, build_lock_paths

    repo, bin_dir, env = sandbox(tmp_path, 'scripts/build.sh')
    shutil.copyfile(ROOT / 'scripts/upload.sh', repo / 'scripts/upload.sh')
    root = repo / 'dist-germany'
    other = repo / 'dist-other'
    for output in (root, other):
        (output / 'site/rivers').mkdir(parents=True)
        (output / 'site/web-index.json').write_text('{}')
        (output / 'build-report.json').write_text('{}')
    fake_command(bin_dir, 'rsync', 'raise AssertionError("upload must not start")')
    _, supervisor, inner = build_lock_paths(root)
    fake_command(bin_dir, 'flussdiagramme-regional-build', f"""import fcntl, subprocess
from pathlib import Path
site = Path('dist-germany/site')
(site / 'rivers').mkdir(parents=True, exist_ok=True)
(site / 'web-index.json').write_text('{{}}')
# Rust can take its native locks. Even after it releases them, an upload
# must wait for the remaining command (including catchment processing).
for path in ({str(supervisor)!r}, {str(inner)!r}):
    with open(path, 'a+b') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
result = subprocess.run(['sh', 'scripts/upload.sh', '--transfer', '--dry-run'],
                        capture_output=True, text=True)
assert result.returncode and 'gerade verwendet' in result.stderr, result
raise SystemExit(7)
""")
    for flags in (['--incremental'], []):
        with build_lock(other, exclusive=True):
            result = run(repo, 'scripts/build.sh', env, *flags)
        assert result.returncode == 7, result.stdout + result.stderr
        with build_lock(root, exclusive=True):
            assert (root / 'site/web-index.json').exists()
