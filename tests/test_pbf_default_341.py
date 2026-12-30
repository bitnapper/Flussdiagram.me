import os
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).parents[1]


def test_update_default_dach_and_explicit_selection_are_respected(tmp_path):
    (tmp_path/'scripts').mkdir()
    for relative in ['scripts/update-pbf.sh','scripts/project-config.sh']:
        shutil.copy(ROOT/relative,tmp_path/relative)
    bin_path=tmp_path/'bin';bin_path.mkdir()
    curl=bin_path/'curl'
    curl.write_text('''#!/usr/bin/env python3
import sys,pathlib
args=sys.argv[1:]
if sys.argv[-1].endswith('/state.txt'): sys.exit(0)
pathlib.Path(args[args.index('--output')+1]).write_bytes(b'PBF test')
pathlib.Path(args[args.index('--dump-header')+1]).write_text('HTTP/1.1 200 OK\\nETag: test\\n')
with pathlib.Path('urls.txt').open('a') as f:f.write(args[-1]+'\\n')
print('200',end='')
''')
    curl.chmod(0o755)
    env={k:v for k,v in os.environ.items() if k not in {'PBF_REGIONS','FLUSSDIAGRAMME_CONFIG'}}
    env['PATH']=str(bin_path)+os.pathsep+env['PATH']
    subprocess.run(['sh','scripts/update-pbf.sh','--download'],cwd=tmp_path,env=env,check=True,capture_output=True)
    assert (tmp_path/'var/pbf/dach-latest.osm.pbf').is_file()
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path/'config/build.local.conf').write_text("PBF_REGIONS='europe/germany'\n")
    subprocess.run(['sh','scripts/update-pbf.sh','--download'],cwd=tmp_path,env=env,check=True,capture_output=True)
    subprocess.run(['sh','scripts/update-pbf.sh','--download','europe/france'],cwd=tmp_path,env=env,check=True,capture_output=True)
    assert (tmp_path/'var/pbf/urls.txt').read_text().splitlines()==[
        'https://download.geofabrik.de/europe/dach-latest.osm.pbf',
        'https://download.geofabrik.de/europe/germany-latest.osm.pbf',
        'https://download.geofabrik.de/europe/france-latest.osm.pbf']
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path/'config/build.local.conf').write_text("PBF_REGIONS=''\n")
    result=subprocess.run(['sh','scripts/update-pbf.sh','--download'],cwd=tmp_path,env=env,capture_output=True)
    assert result.returncode != 0
