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
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
assert '--fail' in sys.argv
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'partial download')
sys.exit(22)
''')
    result = run(repo, "update-pbf.sh", env)
    assert result.returncode == 22
    assert original.read_bytes() == b"previous data"
    assert not list(pbf_dir.glob("*.part.*"))
    assert "PBF-Update fehlgeschlagen" in Path(env["NOTIFICATION_LOG"]).read_text()


def test_successful_pbf_update_promotes_all_downloads(tmp_path):
    repo, bin_dir, env = sandbox(tmp_path, "update-pbf.sh")
    fake_command(bin_dir, "curl", '''import sys
from pathlib import Path
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'new data')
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
