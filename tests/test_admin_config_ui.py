from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which('node') is None, reason='Node.js DOM test unavailable')
def test_configuration_form_workflow():
    root = Path(__file__).parents[1]
    web = root / 'src/flussdiagramme/resources/admin'
    subprocess.run(['node', str(Path(__file__).with_name('admin_config_ui.cjs')),
                    str(web / 'index.html'), str(web / 'admin-config.js')], check=True, timeout=15)
