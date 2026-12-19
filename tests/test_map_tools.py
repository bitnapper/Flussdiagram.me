import json
import subprocess
from pathlib import Path

from flussdiagramme.web_assets import build_object_index


def test_map_and_object_permalink_contract():
    module = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web/river-ids.js'
    subprocess.run(['node', '-e', '''
const assert = require('node:assert/strict');
const ids = require(process.argv[1]);
assert.deepEqual(ids.mapView('#map=18.25/50.852030/13.513380'), {zoom:18.25,lat:50.85203,lon:13.51338});
assert.equal(ids.mapHash(18.25,50.85203,13.51338),'map=18.25/50.852030/13.513380');
for (const hash of ['#map=23/0/0','#map=12/91/0','#map=12/0/181','#map=12/no/0','#map=12//0']) assert.equal(ids.mapView(hash),null);
assert.deepEqual(ids.objectReference('#osm=node/30'),{type:'node',id:30,key:'node/30'});
for (const hash of ['#osm=node/0','#osm=way/-1','#osm=foo/5','#osm=node/9007199254740992']) assert.equal(ids.objectReference(hash),null);
assert.equal(ids.resolveHash('#osm=relation/10',[{river_id:'R10',osm_relation_ids:[10]}]).qid,'R10');
''', str(module)], check=True)


def test_object_index_reuses_cache_updates_and_removes_old_entries(tmp_path):
    river = tmp_path / 'river.json'
    river.write_text(json.dumps({'events':[{'node_id':30},{'object_type':'way','osm_id':42,'way_ids':[43]}]}))
    entry = {'river_id':'R10','artifacts':{'river_json':'river.json'}}
    build_object_index(tmp_path,[entry])
    shard = tmp_path / 'object-index/030.json'
    assert json.loads(shard.read_text()) == {'node/30':['R10']}
    assert json.loads((tmp_path / 'object-index/043.json').read_text()) == {'way/43':['R10']}
    first_mtime = shard.stat().st_mtime_ns
    build_object_index(tmp_path,[entry])
    assert shard.stat().st_mtime_ns == first_mtime
    river.write_text(json.dumps({'events':[{'node_id':31}]}))
    build_object_index(tmp_path,[entry])
    assert json.loads(shard.read_text()) == {}
    assert json.loads((tmp_path / 'object-index/031.json').read_text()) == {'node/31':['R10']}
    build_object_index(tmp_path,[])
    assert json.loads((tmp_path / 'object-index/031.json').read_text()) == {}
