"""Run the setup checks with an isolated toolchain."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture
def checkout(tmp_path):
    root = Path(__file__).parents[1]
    (tmp_path / 'scripts').mkdir()
    for name in ('Makefile', 'scripts/check-tools.sh', 'scripts/project-config.sh'):
        shutil.copyfile(root / name, tmp_path / name)
    tools = tmp_path / 'bin'
    tools.mkdir()
    for name in ('sh', 'dirname'):
        (tools / name).symlink_to(shutil.which(name))
    for name in ('cargo', 'rustc'):
        command = tools / name
        command.write_text('#!/bin/sh\necho "$PWD/target-lib"\n')
        command.chmod(0o755)
    make = shutil.which('make')

    def check(*args):
        return subprocess.run([make, 'check-tools', *args], cwd=tmp_path,
                              env={'PATH': str(tools)}, text=True, capture_output=True)
    return check


def test_default_setup_warns_without_installing(checkout, tmp_path):
    result = checkout()
    assert result.returncode == 0, result.stderr
    for tool in ('ogr2ogr', 'wasm32-unknown-unknown', 'osmium-tool', 'apprise', 'rsync'):
        assert tool in result.stderr
    assert not (tmp_path / '.venv').exists()


def test_selected_config_and_venv_tools(checkout, tmp_path):
    (tmp_path / 'custom.conf').write_text('BUILD_CATCHMENTS=none\nBUILD_BROWSER_DIAGRAMS=0\n')
    binaries = tmp_path / '.venv/bin'
    binaries.mkdir(parents=True)
    (binaries / 'apprise').symlink_to('/bin/sh')
    result = checkout('CONFIG=custom.conf')
    assert result.returncode == 0, result.stderr
    for tool in ('ogr2ogr', 'wasm32-unknown-unknown', 'apprise'):
        assert tool not in result.stderr
    assert 'pyosmium-up-to-date' in result.stderr


def test_installed_wasm_target_and_broken_compiler(checkout, tmp_path):
    lib = tmp_path / 'target-lib'
    lib.mkdir()
    (lib / 'libstd-test.rlib').touch()
    result = checkout()
    assert result.returncode == 0 and 'wasm32-unknown-unknown' not in result.stderr
    (tmp_path / 'bin/rustc').write_text('#!/bin/sh\nexit 1\n')
    (tmp_path / 'bin/cargo').unlink()
    result = checkout()
    assert result.returncode != 0
    assert 'Fehler: rustc' in result.stderr and 'Fehler: cargo' in result.stderr


def test_broken_geodata_binaries_warn_even_when_on_path(checkout, tmp_path):
    for name in ('ogr2ogr', 'osmium'):
        tool = tmp_path / 'bin' / name
        tool.write_text('#!/bin/sh\nexit 127\n')
        tool.chmod(0o755)
    result = checkout()
    assert result.returncode == 0
    for name in ('ogr2ogr', 'osmium'):
        assert f'{name} ist installiert, startet aber nicht' in result.stderr
