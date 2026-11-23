"""Regional entry, review-state compatibility and bounded native scheduling."""
import json
from pathlib import Path
import shutil
import sys
import pytest
from riverfahrplan.build_deferrals import BuildDeferrals, DEFERRALS
from test_native_river_build import worker, osmium, pbf_fixtures, data, execute
from test_native_runtime_profile import call

def checked(run, target):
    assert run.returncode == 0, run.stderr
    report = json.loads(run.stdout)
    assert report == json.loads((target / 'build-report.json').read_text())
    assert report['completed'] and all((n == 0 for n in report['retained_after'].values()))
    return report
