from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js for DOM unit test is unavailable')
def test_admin_ui_fixture_flow():
    root = Path(__file__).parents[1]
    web = root / 'src/flussdiagramme/resources/admin'
    subprocess.run(['node', str(Path(__file__).with_name('admin_ui_smoke.cjs')),
                    str(web / 'index.html'), str(web / 'admin.js')], check=True, timeout=15)
