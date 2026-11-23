"""Reusable GEOS snapshots, typed ownership, accounting and deterministic cleanup."""
from copy import deepcopy
from pathlib import Path
import pytest
from riverfahrplan.worker_session import RustWorkerSession
from test_areas_rust import worker, data, CASES
from riverfahrplan.osm import OsmNode

def threads(session):
    import os
    if not hasattr(session, '_test_host_proc'):
        namespace = os.readlink('/proc/self/ns/pid')
        for root in Path('/proc').iterdir():
            if not root.name.isdigit():
                continue
            try:
                if os.readlink(root / 'ns/pid') != namespace:
                    continue
                ids = next((line for line in (root / 'status').read_text().splitlines() if line.startswith('NSpid:'))).split()[1:]
                if int(ids[-1]) == session.process.pid:
                    session._test_host_proc = root
                    break
            except OSError:
                pass
        assert hasattr(session, '_test_host_proc')
    return [p for p in (session._test_host_proc / 'task').iterdir() if (p / 'comm').read_text().strip() == 'retained-areas']
