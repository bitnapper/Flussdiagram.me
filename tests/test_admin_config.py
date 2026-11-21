"""Literal shell configuration editing, optimistic concurrency and HTTP protection."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shlex
import subprocess
import threading

import pytest

from riverfahrplan.admin_config import ConfigEditor, ConfigConflict, effective, literal, parse, validate
from riverfahrplan.admin_console import AdminServer


@pytest.fixture
def config(tmp_path):
    path = tmp_path / 'build.local.conf'
    path.write_text("# Meine Konfiguration\nPBF_REGIONS='europe/dach'\nexport BUILD_OUTPUT='dist-dach' # Ziel\nBUILD_JOBS=auto\nMY_EXTRA='bleibt erhalten'\n")
    return ConfigEditor(path, tmp_path / 'dist-dach')


def test_edit_preserves_comments_extra_settings_and_backup(config):
    before = config.path.read_bytes()
    snapshot = config.snapshot()
    result = config.save(snapshot['revision'], {'BUILD_JOBS': '4', 'BUILD_NATIVE_CACHE_MIB': '6144'})
    assert result['saved'] and result['revision'] != snapshot['revision']
    assert Path(result['backup']).read_bytes() == before
    content = config.path.read_text()
    assert "export BUILD_OUTPUT='dist-dach' # Ziel" in content
    assert "MY_EXTRA='bleibt erhalten'" in content and '# Meine Konfiguration' in content
    assert 'BUILD_JOBS=4' in content and 'BUILD_NATIVE_CACHE_MIB=6144' in content
    assert stat_mode(Path(result['backup'])) == 0o600


def stat_mode(path):
    return path.stat().st_mode & 0o777


def test_stale_revision_never_overwrites_external_change(config):
    revision = config.snapshot()['revision']
    config.path.write_text('BUILD_OUTPUT=dist-other\n')
    with pytest.raises(ConfigConflict): config.save(revision, {'BUILD_JOBS': '2'})
    assert config.path.read_text() == 'BUILD_OUTPUT=dist-other\n'


def test_new_file_and_noop_do_not_make_extra_backups(tmp_path):
    editor = ConfigEditor(tmp_path / 'new.conf', tmp_path / 'dist')
    assert editor.snapshot()['revision'] is None
    result = editor.save(None, {'PBF_REGIONS': 'europe/dach', 'BUILD_OUTPUT': 'dist-dach'})
    assert result['backup'] is None and result['saved']
    assert stat_mode(editor.path) == 0o600
    again = editor.save(result['revision'], {'BUILD_OUTPUT': 'dist-dach'})
    assert not again['saved'] and again['backup'] is None


@pytest.mark.parametrize('source', [
    'BUILD_OUTPUT=$(touch marker)', 'BUILD_OUTPUT="$HOME/dist"', '. other.conf',
    'if true; then', 'BUILD_OUTPUT=dist-x; touch marker', 'BUILD_OUTPUT= dist-x',
    'BUILD_OUTPUT=~/dist-x', 'BUILD_OUTPUT=one\nBUILD_OUTPUT=two',
    'BUILD_OUTPUT="multiline\nvalue"',
])
def test_complex_config_is_readonly_and_never_executed(tmp_path, source):
    path = tmp_path / 'local.conf'; path.write_text(source + '\n')
    editor = ConfigEditor(path, tmp_path / 'dist')
    snapshot = editor.snapshot()
    assert snapshot['read_only'] and snapshot['warnings']
    with pytest.raises(ValueError): editor.save(snapshot['revision'], {'BUILD_JOBS': '2'})
    assert path.read_text() == source + '\n' and not (tmp_path / 'marker').exists()


@pytest.mark.parametrize('value', ['a b', "a'b", '$(touch marker)', '`touch marker`', '$HOME', 'foo#bar', 'foo #bar', 'a\\b', '~'])
def test_new_values_are_literal_shell_words(tmp_path, value):
    path = tmp_path / 'local.conf'
    editor = ConfigEditor(path, tmp_path / 'dist')
    editor.save(None, {'BUILD_OUTPUT': value})
    assert dict((f['key'], f['value']) for f in editor.snapshot()['fields'])['BUILD_OUTPUT'] == value
    result = subprocess.run(['sh', '-c', '. "$1"; printf "%s" "$BUILD_OUTPUT"', 'sh', str(path)],
                            capture_output=True, text=True, check=True, cwd=tmp_path)
    assert result.stdout == value and not (tmp_path / 'marker').exists()


@pytest.mark.parametrize('source', ["abc#def", "'a # b'", 'foo\\ #bar', '"literal # text"',
    r'"\$HOME"', r'"\`text\`"', r'"a\qb"', r'"a\\b"', "'foo'\"bar\"#baz", '#value'])
def test_hash_and_escaped_whitespace_follow_shell_assignment_semantics(source):
    value, comment = literal(source)
    result = subprocess.run(['sh', '-c', 'BUILD_OUTPUT=' + source + '; printf "%s" "$BUILD_OUTPUT"'],
                            capture_output=True, text=True, check=True)
    assert value == result.stdout and not comment


@pytest.mark.parametrize('updates', [
    {'PBF_REGIONS': '../germany'}, {'PBF_REGIONS': 'europe/germany europe/other/germany'},
    {'BUILD_JOBS': '33'}, {'BUILD_NATIVE_CACHE_MIB': '0'}, {'BUILD_CATCHMENT_JOBS': 'auto'},
    {'BUILD_ENGINE': 'something'}, {'BUILD_OUTPUT': '/'}, {'BUILD_OUTPUT': 'bad\nvalue'},
    {'BUILD_CATCHMENTS': 'unknown'}, {'BUILD_CATCHMENT_CACHE': ''},
])
def test_invalid_values_never_change_file(config, updates):
    revision = config.snapshot()['revision']; before = config.path.read_bytes()
    with pytest.raises(ValueError): config.save(revision, updates)
    assert config.path.read_bytes() == before


def test_python_jobs_default_and_engine_constraints():
    assert effective({'BUILD_ENGINE': 'python'})['BUILD_JOBS'] == '14'
    validate(effective({'BUILD_ENGINE': 'python', 'BUILD_JOBS': '64'}))
    with pytest.raises(ValueError): validate(effective({'BUILD_ENGINE': 'rust', 'BUILD_JOBS': '64'}))


def test_symlinks_fifos_and_build_artifacts_are_rejected(tmp_path):
    root = tmp_path / 'dist'; root.mkdir()
    with pytest.raises(ValueError): ConfigEditor(root / 'config', root)
    target = tmp_path / 'target'; target.write_text('BUILD_OUTPUT=dist-x\n')
    link = tmp_path / 'link'; link.symlink_to(target)
    with pytest.raises(ValueError): ConfigEditor(link, root).snapshot()
    fifo = tmp_path / 'pipe'; os.mkfifo(fifo)
    with pytest.raises(ValueError): ConfigEditor(fifo, root).snapshot()


def test_unknown_fields_rejected_and_file_mode_kept(config):
    config.path.chmod(0o640)
    with pytest.raises(ValueError): config.save(config.snapshot()['revision'], {'EXTRA_EXEC': 'true'})
    config.save(config.snapshot()['revision'], {'BUILD_JOBS': '2'})
    assert stat_mode(config.path) == 0o640


def test_http_config_has_csrf_gate_and_conflict_response(config):
    class Project: root = config.path.parent / 'dist'
    server = AdminServer(Project(), object(), 0, config=config)
    worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
    def call(body=None, token=None):
        client = HTTPConnection('127.0.0.1', server.server_port)
        headers = {'Content-Type': 'application/json'}
        if token: headers['X-CSRF-Token'] = token
        client.request('GET' if body is None else 'POST', '/api/config', body=json.dumps(body) if body is not None else None, headers=headers)
        response = client.getresponse(); result = response.status, json.loads(response.read()); client.close(); return result
    try:
        code, data = call(); assert code == 200
        body = {'revision': data['revision'], 'updates': {'BUILD_JOBS': '2'}}
        assert call(body)[0] == 403
        assert call(body, server.token)[0] == 200
        assert call(body, server.token)[0] == 409
        assert call({**body, 'path': '/tmp/other'}, server.token)[0] == 400
    finally:
        server.shutdown(); server.server_close(); worker.join()


def test_edit_with_crlf_keeps_line_endings_and_inline_comments(tmp_path):
    path = tmp_path / 'local.conf'; path.write_bytes(b'# comment\r\nexport BUILD_JOBS=auto # workers\r\n')
    editor = ConfigEditor(path, tmp_path / 'dist')
    editor.save(editor.snapshot()['revision'], {'BUILD_JOBS': '2'})
    assert path.read_bytes() == b'# comment\r\nexport BUILD_JOBS=2 # workers\r\n'


def test_change_during_save_keeps_external_file(config, monkeypatch):
    revision = config.snapshot()['revision']
    read = config.read; calls = 0
    def concurrent_edit():
        nonlocal calls
        calls += 1
        if calls == 2: config.path.write_text('BUILD_OUTPUT=dist-external\n')
        return read()
    monkeypatch.setattr(config, 'read', concurrent_edit)
    with pytest.raises(ConfigConflict): config.save(revision, {'BUILD_JOBS': '2'})
    assert config.path.read_text() == 'BUILD_OUTPUT=dist-external\n'
