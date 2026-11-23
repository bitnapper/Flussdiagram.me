"""A bounded build must not invent fallback links to unbuilt OSM-only rivers."""
import json
import pytest
from test_native_river_build import execute, worker, osmium, pbf_fixtures, reference

def branch(output):
    river = json.loads((output / 'rivers/QTEST/river.json').read_bytes())
    return next((b for b in river['branches'] if b['way_id'] == 200))

def run(worker, plan):
    result = execute(worker, plan)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report['completed'] and report['summary']['failed'] == 0
    return report
