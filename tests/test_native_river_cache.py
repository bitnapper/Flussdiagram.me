"""Native checkpoints validate contents and survive interrupted directory replacement."""
import json
from copy import deepcopy
import os
import shutil
import signal
import subprocess
import time
import pytest
from test_native_river_build import worker, osmium, pbf_fixtures, data, execute, checked
STATE = '.native-build-state.json'

def artifacts(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.glob('rivers/*/*') if p.name != STATE}
