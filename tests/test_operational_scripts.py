import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).parents[1]


def sandbox(tmp_path, script):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copyfile(ROOT / script, repo / script)
    shutil.copyfile(ROOT / "scripts/notify-job.sh", repo / "scripts/notify-job.sh")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    apprise = bin_dir / "apprise"
    apprise.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTIFICATION_LOG"\n')
    apprise.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "NOTIFICATION_LOG": str(tmp_path / "notification.txt"),
           "COMMAND_LOG": str(tmp_path / "command.json")}
    return repo, bin_dir, env


def fake_command(bin_dir, name, body):
    path = bin_dir / name
    path.write_text(f"#!{sys.executable}\n" + body)
    path.chmod(0o755)


def run(repo, script, env, *args):
    return subprocess.run(["sh", str(repo / script), *args], cwd=repo.parent,
                          env=env, capture_output=True, text=True)


def test_upload_reports_missing_build_without_starting_rsync(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "upload.sh")
    fake_command(bin_dir, "rsync", 'raise RuntimeError("must not be called")\n')
    result = run(repo, "upload.sh", env)
    assert result.returncode == 1
    assert "keinen vorbereiteten Build" in result.stdout
    assert "Upload fehlgeschlagen" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_upload_forwards_dry_run_and_keeps_existing_destination(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "upload.sh")
    (repo / "dist-germany/rivers").mkdir(parents=True)
    (repo / "dist-germany/web-index.json").write_text('{}')
    fake_command(bin_dir, "rsync", "import json,os,sys\nfrom pathlib import Path\nPath(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))\n")
    result = run(repo, "upload.sh", env, "--dry-run")
    assert result.returncode == 0
    args=json.loads(Path(env['COMMAND_LOG']).read_text())
    assert args[-2]=='./dist-germany/'
    assert args[-1]=='burnus.net:/jails/flussdiagramme/usr/local/www/'
    assert all(flag in args for flag in ['--checksum','--delay-updates','--delete-delay','--dry-run','--stats','--exclude=.render-state.json'])
    assert 'Upload erfolgreich' in Path(env['NOTIFICATION_LOG']).read_text()


def test_failed_pbf_download_keeps_previous_file_and_cleans_partial(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "update-pbf.sh")
    pbf_dir = repo / "var/pbf"
    pbf_dir.mkdir(parents=True)
    original = pbf_dir / "hamburg-latest.osm.pbf"
    original.write_bytes(b"previous data")
    validator = original.with_name(original.name + ".http-headers")
    validator.write_text('HTTP/2 200\nETag: "old"\n')
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
assert '--fail' in sys.argv
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'partial download')
sys.exit(22)
''')
    result = run(repo, "update-pbf.sh", env)
    assert result.returncode == 22
    assert original.read_bytes() == b"previous data"
    assert '"old"' in validator.read_text()
    assert not list(pbf_dir.glob("*.part.*"))
    assert "PBF-Update fehlgeschlagen" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_successful_pbf_update_promotes_all_downloads(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "update-pbf.sh")
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'new data')
Path(sys.argv[sys.argv.index('--dump-header')+1]).write_text('HTTP/1.1 200 OK\\r\\nETag: \"v1\"\\r\\n')
print('200', end='')
''')
    result = run(repo, "update-pbf.sh", env)
    assert result.returncode == 0
    assert len(list((repo / "var/pbf").glob("*.osm.pbf"))) == 5
    assert not list((repo / "var/pbf").glob("*.part.*"))
    assert "PBF-Update erfolgreich" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_build_resume_is_explicit_and_summary_is_reported(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "build.sh")
    fake_command(bin_dir, "riverfahrplan-regional-build", '''import json,os,sys
from pathlib import Path
Path(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))
output = Path(sys.argv[max(i for i,a in enumerate(sys.argv) if a == '--output')+1])
output.mkdir(exist_ok=True)
(output / 'build-report.json').write_text(json.dumps({'summary': {
    'rendered_rivers': 4, 'failed_rivers': 0, 'requested_rivers': 4}}))
''')
    result = run(repo, "build.sh", env)
    assert result.returncode == 0
    assert "--resume" not in json.loads(Path(env["COMMAND_LOG"]).read_text())
    assert "4 neu gebaut, 0 wiederverwendet" in Path(env["NOTIFICATION_LOG"]).read_text()
    result = run(repo, "build.sh", env, "--resume")
    assert result.returncode == 0
    assert "--resume" in json.loads(Path(env["COMMAND_LOG"]).read_text())
    result = run(repo, "build.sh", env, "--output", "dist-other")
    assert result.returncode == 0
    assert (repo / "dist-other/build-report.json").is_file()
    assert "Build erfolgreich" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_upload_preserves_rsync_failure_in_notification(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'upload.sh')
    (repo / 'dist-harz/rivers').mkdir(parents=True)
    (repo / 'dist-harz/web-index.json').write_text(json.dumps({'schema_version':1,'rivers':[],'tiles':[]}))
    (repo / 'dist-harz/index.html').write_text('site')
    fake_command(bin_dir, 'rsync', 'import sys\nsys.exit(7)\n')
    result = run(repo, 'upload.sh', env, '--source', 'dist-harz')
    assert result.returncode == 7
    assert 'Upload fehlgeschlagen (Exit 7)' in Path(env['NOTIFICATION_LOG']).read_text()



def test_conditional_pbf_download_skips_only_existing_validated_files(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'update-pbf.sh')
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
    result = run(repo, 'update-pbf.sh', env)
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
        repo, bin_dir, env = sandbox(case, 'update-pbf.sh')
        pbf_dir = repo / 'var/pbf'
        pbf_dir.mkdir(parents=True)
        original = pbf_dir / 'hamburg-latest.osm.pbf'
        original.write_bytes(b'previous data')
        # No validator: an unsolicited 304 must not count as success.
        fake_command(bin_dir, 'curl', f"print('{status}', end='')\n")
        result = run(repo, 'update-pbf.sh', env)
        assert result.returncode != 0
        assert original.read_bytes() == b'previous data'
        assert not list(pbf_dir.glob('*.part.*'))


def test_upload_excludes_diagnostics_before_option_terminator(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'upload.sh')
    (repo / 'dist-germany/rivers').mkdir(parents=True)
    (repo / 'dist-germany/web-index.json').write_text('{}')
    fake_command(bin_dir, 'rsync', "import json,os,sys\nfrom pathlib import Path\nPath(os.environ['COMMAND_LOG']).write_text(json.dumps(sys.argv[1:]))\n")
    result = run(repo, 'upload.sh', env, '--dry-run')
    assert result.returncode == 0, result.stdout + result.stderr
    args = json.loads(Path(env['COMMAND_LOG']).read_text())
    split = args.index('--')
    assert args[split+1:] == ['./dist-germany/', 'burnus.net:/jails/flussdiagramme/usr/local/www/']
    expected = ['.render-state.json', '/build-metrics-details.json.gz', '/build-metrics.json',
                '/build-report.json', '/catchments-audit.csv', '/catchments-official.csv',
                '/catchments-report.json', '/catchments-state.json', '/fonts/README.md',
                '/icons/README.md']
    assert all('--exclude='+path in args[:split] for path in expected)
    assert '--delete-excluded' in args[:split]
    assert '--dry-run' in args[:split]


def test_build_cleanup_removes_stale_and_hidden_files_only_in_output(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'build.sh')
    output = repo / 'dist-custom'
    (output / 'rivers/old').mkdir(parents=True)
    (output / 'build-report.json').write_text('{}')
    (output / '.render-state.json').write_text('old')
    (repo / 'keep.txt').write_text('keep')
    fake_command(bin_dir, 'riverfahrplan-regional-build', "import json,os\nfrom pathlib import Path\np=Path('dist-custom')\nassert list(p.iterdir()) == []\nPath(os.environ['COMMAND_LOG']).write_text('started')\n(p / 'build-report.json').write_text('{\"summary\":{\"rendered_rivers\":0,\"requested_rivers\":0,\"failed_rivers\":0}}')\n")
    result = run(repo, 'build.sh', env, '--output=dist-custom')
    assert result.returncode == 0, result.stdout + result.stderr
    assert (repo / 'keep.txt').read_text() == 'keep'
    assert Path(env['COMMAND_LOG']).read_text() == 'started'


def test_build_cleanup_preserves_resume_and_incremental_artifacts(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'build.sh')
    output = repo / 'dist-germany'
    output.mkdir()
    (output / 'old.txt').write_text('keep')
    fake_command(bin_dir, 'riverfahrplan-regional-build', "from pathlib import Path\nimport json,time\nassert Path('dist-germany/old.txt').read_text() == 'keep'\nPath('dist-germany/build-report.json').write_text(json.dumps({'stamp':time.time_ns(),'summary':{'rendered_rivers':0,'requested_rivers':0,'failed_rivers':0}}))\n")
    for flag in ['--resume', '--incremental']:
        result = run(repo, 'build.sh', env, flag)
        assert result.returncode == 0, result.stdout + result.stderr


def test_build_cleanup_rejects_unsafe_and_unrecognized_targets(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, 'build.sh')
    outside = tmp_path / 'dist-outside'
    outside.mkdir()
    (outside / 'build-report.json').write_text('{}')
    (repo / 'dist-link').symlink_to(outside, target_is_directory=True)
    (repo / 'dist-unknown').mkdir()
    (repo / 'dist-unknown/precious').write_text('keep')
    fake_command(bin_dir, 'riverfahrplan-regional-build', 'raise RuntimeError("must not start")\n')
    for target in ['.', '/', str(outside), 'dist-link', 'dist-link/', 'dist-unknown']:
        result = run(repo, 'build.sh', env, '--output', target)
        assert result.returncode == 2, (target, result.stdout, result.stderr)
    assert (outside / 'build-report.json').read_text() == '{}'
    assert (repo / 'dist-unknown/precious').read_text() == 'keep'
    assert not Path(env['COMMAND_LOG']).exists()
    assert run(repo, 'build.sh', env, '--output').returncode == 2
    assert run(repo, 'build.sh', env, '--output=').returncode == 2
