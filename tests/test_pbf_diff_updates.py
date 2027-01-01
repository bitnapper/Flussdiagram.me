"""Exercise update transactions and replication progress without external downloads."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_operational_scripts import sandbox, fake_command, run

FEED = "https://download.geofabrik.de/europe/dach/updates"


def setup_update(tmp_path, mode="success", feed=FEED, sequence=1):
    repo, bin_dir, env = sandbox(tmp_path, "scripts/update-pbf.sh")
    (repo / 'config').mkdir(exist_ok=True)
    (repo / "config/build.local.conf").write_text("PBF_REGIONS='europe/dach'\n")
    folder = repo / "var/pbf"
    folder.mkdir(parents=True)
    pbf = folder / "dach-latest.osm.pbf"
    pbf.write_text(json.dumps({"url": feed, "seq": sequence, "data": "old"}))
    pbf.with_name(pbf.name + ".http-headers").write_text('HTTP/2 200\nETag: "old"\n')
    env["DIFF_MODE"] = mode
    fake_command(bin_dir, "osmium", '''import sys,json
from pathlib import Path
if '-e' in sys.argv:
    import os
    print(json.dumps({'data':{'count':{'nodes':1}},'header':{'option':json.loads(os.environ.get('SNAPSHOT_OPTIONS','{}'))}}))
    sys.exit(0)
value=json.loads(Path(sys.argv[-1]).read_text())
field=sys.argv[sys.argv.index('-g')+1]
if field.endswith('timestamp'):print('2026-12-23T21:21:27Z')
else:print(value['url'] if field.endswith('base_url') else value['seq'])
''')
    fake_command(bin_dir, "pyosmium-up-to-date", '''import sys,json,os
from pathlib import Path
args=sys.argv[1:]
with Path(os.environ['COMMAND_LOG']).open('a') as f:f.write(json.dumps(args)+'\\n')
value=json.loads(Path(args[-1]).read_text())
assert args[args.index('--server')+1] == value['url']
assert args[args.index('--format')+1] == 'pbf'
assert '--ignore-osmosis-headers' not in args
out=Path(args[args.index('--outfile')+1]);assert not out.exists()
assert Path(os.environ.get('PBF_FILE', 'dach-latest.osm.pbf')).read_text().find('"old"') >= 0
mode=os.environ['DIFF_MODE']
if mode=='nochange':sys.exit(0)
if mode=='missing1':sys.exit(1)
if mode=='laterfail' and value['seq']>1:sys.exit(3)
if mode=='empty':out.write_bytes(b'');sys.exit(0)
if mode=='invalid':out.write_text('broken');sys.exit(0)
if mode!='stuck':value['seq']+=1
value['data']='updated'
if mode=='wrongfeed':value['url']='https://planet.osm.org/replication/hour/'
out.write_text(json.dumps(value))
if mode=='signal':sys.exit(130)
if mode=='fail':sys.exit(3)
sys.exit(1 if mode in ('chunks','laterfail','stuck') and value['seq']<3 else 0)
''')
    fake_command(bin_dir, "curl", '''import sys,os
from pathlib import Path
assert '--show-error' in sys.argv
if sys.argv[-1].endswith('/state.txt'):
    assert '--silent' in sys.argv
    Path(os.environ['COMMAND_LOG']+'.state').write_text(sys.argv[-1])
    if os.environ['DIFF_MODE']=='offline': sys.exit(22)
    seq = 1 if os.environ['DIFF_MODE']=='nochange' else 2
    print('sequenceNumber='+str(seq))
    print(r'timestamp=2026-12-2'+str(2+seq)+r'T21\\:21\\:27Z')
    sys.exit(0)
assert '--silent' not in sys.argv
assert '--header' not in sys.argv
Path(os.environ['COMMAND_LOG']+'.curl').write_text(sys.argv[-1])
Path(sys.argv[sys.argv.index('--output')+1]).write_bytes(b'full snapshot')
Path(sys.argv[sys.argv.index('--dump-header')+1]).write_text('HTTP/2 200\\nETag: "new"\\n')
print('200',end='')
''')
    return repo, bin_dir, env, pbf


@pytest.mark.parametrize('selection', ["PBF_REGIONS='europe/dach'", "PBF_REGIONS=$(printf europe/dach)"])
def test_configured_update_accepts_shell_config_and_still_uses_diffs(tmp_path, selection):
    repo, _, env, pbf = setup_update(tmp_path)
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text(selection + '\nBUILD_RUST_COMMAND="$PWD/rust/worker"\n')
    result = run(repo, 'scripts/update-pbf.sh', env, '--download', '--require-regions')
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'PBF-Auswahl: europe/dach' in result.stdout
    assert json.loads(pbf.read_text())['seq'] == 2
    assert not Path(env['COMMAND_LOG'] + '.curl').exists()


def test_required_regions_never_fall_back_to_default_extract(tmp_path):
    repo, _, env, pbf = setup_update(tmp_path)
    env.pop('PBF_REGIONS', None)
    (repo / 'config').mkdir(exist_ok=True)
    (repo / 'config/build.local.conf').write_text('BUILD_RUST_COMMAND="$PWD/rust/worker"\n')
    before = pbf.read_bytes()
    result = run(repo, 'scripts/update-pbf.sh', env, '--download', '--require-regions')
    assert result.returncode != 0
    assert 'Keine PBF-Auswahl' in result.stderr
    assert pbf.read_bytes() == before
    assert not Path(env['COMMAND_LOG']).exists()
    assert not Path(env['COMMAND_LOG'] + '.curl').exists()


@pytest.mark.parametrize("mode,sequence,calls", [("success", 2, 1), ("chunks", 3, 2)])
def test_diffs_publish_only_complete_update_and_invalidate_http_headers(tmp_path, mode, sequence, calls):
    repo, _, env, pbf = setup_update(tmp_path, mode)
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Aktueller Stand: 2026-12-23T21:21:27Z (Sequenz 1)\nNeuer Stand:     2026-12-24T21:21:27Z (Sequenz 2)" in result.stdout
    assert json.loads(pbf.read_text())["seq"] == sequence
    assert len(Path(env["COMMAND_LOG"]).read_text().splitlines()) == calls
    assert not pbf.with_name(pbf.name + ".http-headers").exists()
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()
    assert not list(pbf.parent.glob("*.part.*"))
    assert "1 aktualisiert, 0 unverändert" in Path(env["NOTIFICATION_LOG"]).read_text()


@pytest.mark.parametrize("feed", [
    FEED, FEED + "/", FEED.replace("https:", "http:"),
    "https://download.geofabrik.de/europe/dach-updates",
    "http://download.geofabrik.de/europe/dach-updates/",
])
def test_current_and_legacy_geofabrik_feed_urls_use_diffs(tmp_path, feed):
    repo, _, env, pbf = setup_update(tmp_path, feed=feed)
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(pbf.read_text())["seq"] == 2
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()


def test_make_update_prefers_project_osmium_without_venv_activation(tmp_path):
    repo, bin_dir, env, _ = setup_update(tmp_path, "nochange")
    local = repo / ".venv/bin"
    local.mkdir(parents=True)
    (bin_dir / "osmium").rename(local / "osmium")
    fake_command(bin_dir, "osmium", "import sys; sys.exit(127)")
    result = subprocess.run(["make", "update-pbf"], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == [
        "Lokal  2026-12-23T21:21:27Z  #1",
        "Neu    2026-12-23T21:21:27Z  #1",
    ]
    assert "0 aktualisiert, 1 unverändert" in Path(env["NOTIFICATION_LOG"]).read_text()
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()


def test_noop_preserves_pbf_mtime_bytes_and_http_headers(tmp_path):
    repo, _, env, pbf = setup_update(tmp_path, "nochange")
    previous = pbf.read_bytes(), pbf.stat().st_mtime_ns
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("2026-12-23T21:21:27Z (Sequenz 1)") == 2
    assert not Path(env["COMMAND_LOG"]).exists()
    assert "Lade Änderungen" not in result.stdout
    assert (pbf.read_bytes(), pbf.stat().st_mtime_ns) == previous
    assert '"old"' in pbf.with_name(pbf.name + ".http-headers").read_text()
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()
    assert not list(pbf.parent.glob("*.part.*"))


@pytest.mark.parametrize("mode", ["fail", "laterfail", "stuck", "empty", "missing1", "invalid", "wrongfeed"])
def test_unusable_diff_falls_back_to_unconditional_full_download(tmp_path, mode):
    repo, _, env, pbf = setup_update(tmp_path, mode)
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert pbf.read_bytes() == b"full snapshot"
    assert '"new"' in pbf.with_name(pbf.name + ".http-headers").read_text()
    assert Path(env["COMMAND_LOG"] + ".curl").read_text().endswith('/europe/dach-latest.osm.pbf')
    assert not list(pbf.parent.glob("*.part.*"))


@pytest.mark.parametrize("feed,sequence", [("https://planet.osm.org/replication/hour/", 1),
    ("https://download.geofabrik.de/europe/germany-updates", 1), ("", 1), (FEED, "")])
def test_missing_or_wrong_regional_state_never_runs_replication(tmp_path, feed, sequence):
    repo, _, env, pbf = setup_update(tmp_path, feed=feed, sequence=sequence)
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not Path(env["COMMAND_LOG"]).exists()
    assert pbf.read_bytes() == b"full snapshot"
    assert Path(env["COMMAND_LOG"] + ".state").read_text() in {
        FEED + "/state.txt", "https://download.geofabrik.de/europe/dach-updates/state.txt"
    }


def test_full_option_bypasses_diffs_and_cached_http_validator(tmp_path):
    repo, _, env, pbf = setup_update(tmp_path)
    result = run(repo, "scripts/update-pbf.sh", env, "--full")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not Path(env["COMMAND_LOG"]).exists()
    assert pbf.read_bytes() == b"full snapshot"
    assert "Voll-Download für dach-latest.osm.pbf angefordert" in result.stdout
    assert "Sequenz 1" in result.stdout and "Sequenz 2" in result.stdout


def test_missing_tool_retains_conditional_download_fallback(tmp_path):
    repo, bin_dir, env, pbf = setup_update(tmp_path)
    (bin_dir / "pyosmium-up-to-date").unlink()
    for name in ("sh", "bash", "dirname", "mktemp", "rm", "mv", "awk", "tee", "python3", "date", "cat", "tail", "sed", "mkdir"):
        (bin_dir / name).symlink_to(shutil.which(name))
    env["PATH"] = str(bin_dir)
    fake_command(bin_dir, "curl", '''import sys
if sys.argv[-1].endswith('/state.txt'):
    print('sequenceNumber=2')
    sys.exit(0)
assert 'If-None-Match: "old"' in sys.argv
print('304',end='')
''')
    previous = pbf.read_bytes(), pbf.stat().st_mtime_ns
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (pbf.read_bytes(), pbf.stat().st_mtime_ns) == previous
    assert "pyosmium-up-to-date fehlt" in result.stdout
    assert "Sequenz 1" in result.stdout and "Sequenz 2" in result.stdout
    assert not Path(env["COMMAND_LOG"]).exists()


def test_interrupted_update_keeps_original_and_does_not_start_download(tmp_path):
    repo, _, env, pbf = setup_update(tmp_path, "signal")
    previous = pbf.read_bytes()
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 130
    assert pbf.read_bytes() == previous
    assert '"old"' in pbf.with_name(pbf.name + ".http-headers").read_text()
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()
    assert not list(pbf.parent.glob("*.part.*"))


def test_failed_diff_and_full_download_preserve_original(tmp_path):
    repo, bin_dir, env, pbf = setup_update(tmp_path, "laterfail")
    previous = pbf.read_bytes()
    fake_command(bin_dir, "curl", 'import sys\nsys.exit(22)\n')
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 22
    assert pbf.read_bytes() == previous
    assert '"old"' in pbf.with_name(pbf.name + ".http-headers").read_text()
    assert not list(pbf.parent.glob("*.part.*"))


def test_real_pyosmium_applies_diff_and_then_detects_noop(tmp_path):
    osmium = pytest.importorskip("osmium")
    import datetime as dt
    repo, bin_dir, env, pbf = setup_update(tmp_path)
    header = osmium.io.Header()
    header.set("osmosis_replication_base_url", FEED)
    header.set("osmosis_replication_sequence_number", "1")
    header.set("osmosis_replication_timestamp", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    with osmium.SimpleWriter(str(pbf), header=header, overwrite=True) as writer:
        writer.add_node(osmium.osm.mutable.Node(id=1, version=1, location=(10, 51), tags={"name": "old"}))
    fake_command(bin_dir, "osmium", '''import sys,osmium
with osmium.io.Reader(sys.argv[-1]) as reader:
    print(reader.header().get(sys.argv[sys.argv.index('-g')+1].removeprefix('header.option.')))
''')
    # Real tool and merge implementation; only the network responses are replaced.
    fake_command(bin_dir, "pyosmium-up-to-date", '''import sys,gzip,datetime as dt
from osmium.replication.server import ReplicationServer,OsmosisState
from osmium.tools.pyosmium_up_to_date import main
stamp=dt.datetime.now(dt.timezone.utc)
ReplicationServer.get_state_info=lambda self,seq=None:OsmosisState(seq or 2,stamp)
xml='<osmChange version="0.6"><modify><node id="1" version="2" lat="52" lon="11"><tag k="name" v="changed"/></node></modify></osmChange>'
ReplicationServer.get_diff_block=lambda self,seq:gzip.compress(xml.encode())
sys.exit(main())
''')
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not Path(env["COMMAND_LOG"] + ".curl").exists(), result.stdout + result.stderr
    with osmium.io.Reader(str(pbf)) as reader:
        assert reader.header().get("osmosis_replication_sequence_number") == "2"
    nodes = [(node.id, node.version, node.tags.get("name")) for node in osmium.FileProcessor(str(pbf))]
    assert nodes == [(1, 2, "changed")]
    previous = pbf.read_bytes(), pbf.stat().st_mtime_ns
    result = run(repo, "scripts/update-pbf.sh", env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (pbf.read_bytes(), pbf.stat().st_mtime_ns) == previous
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()


def test_europe_make_shows_gap_and_completed_batch(tmp_path):
    feed = "https://download.geofabrik.de/europe-updates"
    repo, _, env, pbf = setup_update(tmp_path, feed=feed)
    env["PBF_FILE"] = "europe-latest.osm.pbf"
    pbf.rename(pbf.with_name(env["PBF_FILE"]))
    (repo / "config/build.local.conf").write_text("PBF_REGIONS='europe'\n")
    result = subprocess.run(["make", "update-pbf"], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert Path(env["COMMAND_LOG"] + ".state").read_text() == feed + "/state.txt"
    assert "Lokal  2026-12-23T21:21:27Z  #1" in result.stdout
    assert "Neu    2026-12-24T21:21:27Z  #2" in result.stdout
    assert "Rückstand für europe: 1 Sequenzschritt" in result.stdout
    assert "Diff-Paket abgeschlossen: Sequenz 2 (Ziel 2)" in result.stdout
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()


def test_preview_failure_does_not_prevent_replication(tmp_path):
    repo, _, env, pbf = setup_update(tmp_path, mode="offline")
    result = run(repo, "scripts/update-pbf.sh", env, "--download")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Zielsequenz" in result.stderr
    assert "Ziel unbekannt" in result.stdout
    assert json.loads(pbf.read_text())["seq"] == 2
    assert not Path(env["COMMAND_LOG"] + ".curl").exists()


@pytest.mark.parametrize('options', [
    {'osmosis_replication_sequence_number': '3'},
    {'osmosis_replication_timestamp': '2026-12-22T21:21:27Z'},
    {'osmosis_replication_base_url': FEED.replace('dach', 'germany')},
])
def test_full_snapshot_rejects_regressions_and_wrong_region(tmp_path, options):
    repo, _, env, pbf = setup_update(tmp_path, sequence=4)
    env['SNAPSHOT_OPTIONS'] = json.dumps(options)
    old = pbf.read_bytes()
    result = run(repo, 'scripts/update-pbf.sh', env, '--full')
    assert result.returncode != 0 and 'Ungültiger PBF-Download' in result.stdout
    assert pbf.read_bytes() == old
    assert '"old"' in pbf.with_name(pbf.name + '.http-headers').read_text()
    assert not list(pbf.parent.glob('*.part.*'))


@pytest.mark.skipif(not shutil.which('osmium'), reason='requires osmium-tool')
def test_real_osmium_checks_full_body_before_replacing_snapshot(tmp_path):
    repo, bin_dir, env, pbf = setup_update(tmp_path)
    (bin_dir / 'osmium').unlink()
    snapshot = tmp_path / 'snapshot.osm.pbf'
    subprocess.run(['osmium', 'cat', '-F', 'opl', '-o', snapshot, '-'],
                   input=b'n1 v1 x10 y52\n', check=True)
    valid = snapshot.read_bytes()
    pbf.write_bytes(valid)
    env['SNAPSHOT'] = str(snapshot)
    fake_command(bin_dir, 'curl', '''import os, shutil, sys
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
shutil.copyfile(os.environ['SNAPSHOT'], sys.argv[sys.argv.index('--output')+1])
print('200', end='')
''')
    for candidate in (b'<html>Error</html>', valid[:-5], valid):
        snapshot.write_bytes(candidate)
        result = run(repo, 'scripts/update-pbf.sh', env, '--download', '--full')
        assert (result.returncode == 0) == (candidate == valid), result.stderr
        assert pbf.read_bytes() == valid
        if candidate != valid:
            assert '"old"' in pbf.with_name(pbf.name + '.http-headers').read_text()
        assert not list(pbf.parent.glob('*.part.*'))
