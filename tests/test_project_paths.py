"""Shared defaults across shell entry points, admin and local exports."""
import os
from pathlib import Path
import subprocess

import pytest

from riverfahrplan.admin_config import ConfigEditor
from riverfahrplan.project_paths import default_config_path
from riverfahrplan.wikidata_export_paths import export_site

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize('legacy,preferred', [(False, False), (True, False), (False, True), (True, True)])
def test_config_selection_agrees_for_shell_python_and_exports(tmp_path, monkeypatch, legacy, preferred):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('RIVERFAHRPLAN_CONFIG', raising=False)
    monkeypatch.delenv('BUILD_OUTPUT', raising=False)
    if legacy:
        (tmp_path / 'build.local.conf').write_text('BUILD_OUTPUT=old-output\n')
    if preferred:
        (tmp_path / 'config').mkdir()
        (tmp_path / 'config/build.local.conf').write_text('BUILD_OUTPUT=new-output\n')
    expected = tmp_path / ('build.local.conf' if legacy and not preferred else 'config/build.local.conf')
    assert default_config_path(tmp_path) == expected
    command = 'repo_root=$1; . "$2"; printf "%s" "$project_config"'
    result = subprocess.run(['sh', '-ec', command, 'test', str(tmp_path), str(ROOT / 'scripts/project-config.sh')],
                            env=os.environ.copy(), capture_output=True, text=True, check=True)
    assert Path(result.stdout) == expected
    make = subprocess.run(['make', '-n', '-f', str(ROOT / 'Makefile'), 'build'],
                          capture_output=True, text=True, check=True)
    assert f'RIVERFAHRPLAN_CONFIG="{expected.relative_to(tmp_path)}"' in make.stdout
    assert export_site() == tmp_path / ('new-output' if preferred else 'old-output' if legacy else 'dist-germany')


def test_new_default_directory_created_only_on_save(tmp_path):
    path = default_config_path(tmp_path)
    editor = ConfigEditor(path, tmp_path / 'dist')
    assert editor.snapshot()['revision'] is None
    assert not path.parent.exists()
    result = editor.save(None, {'BUILD_OUTPUT': 'dist', 'BUILD_JOBS': '2'})
    assert result['saved'] and path.is_file()


def test_explicit_export_config_still_wins(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config/build.local.conf').write_text('BUILD_OUTPUT=default\n')
    explicit = tmp_path / 'custom.conf'
    explicit.write_text('BUILD_OUTPUT=explicit\n')
    monkeypatch.setenv('RIVERFAHRPLAN_CONFIG', str(explicit))
    assert export_site() == tmp_path / 'explicit'
