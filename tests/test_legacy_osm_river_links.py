"""Legacy internal IDs must resolve through the existing OSM lookup."""
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which('node') is None, reason='Node unavailable')
def test_legacy_relation_and_way_links_also_follow_current_wikidata_identity():
    module = Path(__file__).parents[1] / 'src/flussdiagramme/resources/web/river-ids.js'
    subprocess.run(['node', '-e', '''
const assert = require('node:assert/strict');
const ids = require(process.argv[1]);
let entries = [{river_id:'R3019351', wikidata_id:null, osm_relation_ids:[3019351]},
               {river_id:'W127948762', wikidata_id:null, osm_way_ids:[127948762]},
               {wikidata_id:'Q1'}];
assert.equal(ids.resolveHash('#river=R3019351',entries).qid,'R3019351');
assert.equal(ids.resolveHash('#river=W127948762',entries).qid,'W127948762');
assert.equal(ids.resolveHash('#river=Q1',entries).qid,'Q1');
assert.equal(ids.resolveHash('#osm=relation/3019351',entries).qid,'R3019351');
assert.equal(ids.resolveHash('#river=R0',entries).status,'missing');
assert.equal(ids.resolveHash('#river=W0',entries).status,'missing');
assert.equal(ids.resolveHash('#wikidata=R3019351',entries).status,'missing');
entries = [{wikidata_id:'Q141638649',osm_relation_ids:[3019351],osm_way_ids:[127948762]}];
assert.equal(ids.resolveHash('#river=R3019351',entries).qid,'Q141638649');
assert.equal(ids.resolveHash('#river=W127948762',entries).qid,'Q141638649');
assert.equal(ids.resolveHash('#wikidata=Q141638649',entries).qid,'Q141638649');
''', str(module)], check=True)
