"""Literal shell configuration editing, optimistic concurrency and HTTP protection."""
from http.client import HTTPConnection
import errno
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import threading

import pytest

from flussdiagramme.admin_config import ConfigEditor, ConfigConflict, effective, literal, parse, validate
from flussdiagramme.admin_console import AdminServer


@pytest.mark.parametrize('selection', ['default', 'explicit', 'environment', 'existing'])
def test_console_initializes_selected_config_before_serving(tmp_path, monkeypatch, selection):
    from flussdiagramme import admin_console
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('FLUSSDIAGRAMME_CONFIG', raising=False)
    output = tmp_path / 'dist-dach'
    path = tmp_path / 'config/build.local.conf'
    extra = []
    if selection == 'explicit':
        path = tmp_path / 'private/custom.conf'
        extra = ['--config', str(path)]
    elif selection == 'environment':
        path = tmp_path / 'private/environment.conf'
        monkeypatch.setenv('FLUSSDIAGRAMME_CONFIG', str(path))
    elif selection == 'existing':
        path.parent.mkdir()
        path.write_text('# Bestehende Konfiguration bleibt erhalten\nBUILD_OUTPUT=dist-custom\n')
    before = path.read_bytes() if path.exists() else None
    def stop(project, jobs, *args, config, **kwargs):
        assert config.path == path
        fields = {field['key']: field['value'] for field in config.snapshot()['fields']}
        assert fields['BUILD_BROWSER_DIAGRAMS'] == '1'
        if before is None:
            assert fields['PBF_REGIONS'] == 'europe/dach'
            assert fields['BUILD_OUTPUT'] == str(output)
            assert stat_mode(path) == 0o600
        else:
            assert path.read_bytes() == before
        raise KeyboardInterrupt
    monkeypatch.setattr(admin_console, 'AdminServer', stop)
    admin_console.main(['--output', 'dist-dach', '--no-browser', *extra])


def test_initialization_never_replaces_existing_or_racing_files(tmp_path, monkeypatch):
    editor = ConfigEditor(tmp_path / 'config/build.local.conf', tmp_path / 'dist-dach')
    link = os.link
    def competing_writer(source, target):
        Path(target).write_text('# externe Änderung\n')
        link(source, target)
    monkeypatch.setattr(os, 'link', competing_writer)
    assert not editor.initialize(tmp_path / 'dist-dach')
    assert editor.path.read_text() == '# externe Änderung\n'
    assert not editor.initialize(tmp_path / 'dist-dach')
    editor.path.write_bytes(b'')
    assert not editor.initialize(tmp_path / 'dist-dach')
    assert editor.path.read_bytes() == b''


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


def test_saving_missing_file_without_changes_writes_displayed_defaults(tmp_path):
    path = tmp_path / 'config/build.local.conf'
    output = tmp_path / 'dist-dach'
    editor = ConfigEditor(path, output)
    snapshot = editor.snapshot()
    shown = {field['key']: field['value'] for field in snapshot['fields']}
    assert snapshot['revision'] is None
    assert shown['BUILD_OUTPUT'] == str(output)
    result = editor.save(snapshot['revision'], {})
    assert result['saved'] and result['backup'] is None and path.is_file()
    assert parse(path.read_text())[1] == shown
    assert stat_mode(path) == 0o600
    before = path.stat().st_mtime_ns
    assert not editor.save(result['revision'], {})['saved']
    assert path.stat().st_mtime_ns == before


def test_creating_config_while_saving_preserves_external_file(tmp_path, monkeypatch):
    editor = ConfigEditor(tmp_path / 'config/build.local.conf', tmp_path / 'dist-dach')
    link = os.link
    def competing_writer(source, target):
        Path(target).write_text('# externe Konfiguration\n')
        link(source, target)
    monkeypatch.setattr(os, 'link', competing_writer)
    with pytest.raises(ConfigConflict): editor.save(None, {})
    assert editor.path.read_text() == '# externe Konfiguration\n'


@pytest.mark.parametrize('source', [
    'BUILD_OUTPUT=$(touch marker)', 'BUILD_OUTPUT="$HOME/dist"', '. other.conf',
    'if true; then BUILD_OUTPUT=dist-x; fi', 'BUILD_OUTPUT=dist-x; touch marker', 'BUILD_OUTPUT= dist-x',
    'BUILD_OUTPUT=~/dist-x', 'BUILD_OUTPUT=one\nBUILD_OUTPUT=two',
    'BUILD_OUTPUT="multiline\nvalue"',
])
def test_complex_config_can_be_edited_without_executing_shell(tmp_path, source):
    path = tmp_path / 'local.conf'; path.write_text(source + '\n')
    editor = ConfigEditor(path, tmp_path / 'dist')
    snapshot = editor.snapshot()
    assert not snapshot['read_only'] and snapshot['warnings']
    editor.save(snapshot['revision'], {'BUILD_JOBS': '2'})
    assert path.read_text().startswith(source + '\n') and not (tmp_path / 'marker').exists()
    assert 'BUILD_JOBS=2' in path.read_text()


@pytest.mark.parametrize('source', ['if true; then', 'BUILD_OUTPUT="unclosed', 'BUILD_JOBS=$(unclosed', 'cat <<END\ntext'])
def test_incomplete_shell_syntax_cannot_be_changed_by_appending_settings(tmp_path, source):
    path=tmp_path/'local.conf'; path.write_text(source+'\n')
    editor=ConfigEditor(path,tmp_path/'dist')
    snapshot=editor.snapshot()
    assert snapshot['read_only']
    with pytest.raises(ValueError): editor.save(snapshot['revision'],{'BUILD_JOBS':'2'})
    assert path.read_text()==source+'\n'


def test_dynamic_fields_are_preserved_and_overrides_replace_one_managed_block(tmp_path):
    path=tmp_path/'local.conf'; marker=tmp_path/'marker'
    original=("# original\nPBF_REGIONS='europe/dach'\nBUILD_OUTPUT=\"$PWD/dist-dach\"\n"
        'BUILD_RUST_COMMAND="$PWD/rust/worker"\n'
        f'BUILD_JOBS=$(printf x >> {shlex.quote(str(marker))}; printf 4)\n')
    path.write_text(original)
    editor=ConfigEditor(path,tmp_path/'dist')
    snapshot=editor.snapshot(); fields={f['key']:f for f in snapshot['fields']}
    assert fields['BUILD_RUST_COMMAND']['dynamic'] and fields['BUILD_RUST_COMMAND']['value']==''
    assert not fields['PBF_REGIONS']['dynamic'] and fields['PBF_REGIONS']['value']=='europe/dach'
    saved=editor.save(snapshot['revision'],{'BUILD_JOBS':'2','BUILD_OUTPUT':'dist-user'})
    assert path.read_text().startswith(original) and not marker.exists()
    assert Path(saved['backup']).read_text()==original
    saved=editor.save(saved['revision'],{'BUILD_JOBS':'3'})
    assert path.read_text().count('# BEGIN FLUSSDIAGRAMME ADMIN SETTINGS')==1
    assert 'BUILD_JOBS=2\n' not in path.read_text()
    assert not marker.exists()
    fields={f['key']:f for f in saved['fields']}
    assert fields['BUILD_RUST_COMMAND']['dynamic'] and fields['BUILD_JOBS']['value']=='3'
    same=editor.save(saved['revision'],{'BUILD_JOBS':'3'})
    assert not same['saved'] and same['backup'] is None
    result=subprocess.run(['sh','-c','. "$1"; printf "%s|%s|%s" "$BUILD_JOBS" "$BUILD_OUTPUT" "$BUILD_RUST_COMMAND"',
        'sh',str(path)],cwd=tmp_path,text=True,capture_output=True,check=True)
    assert result.stdout==f'3|dist-user|{tmp_path}/rust/worker'
    assert marker.read_text()=='x'


def test_marker_text_in_a_heredoc_is_not_replaced(tmp_path):
    source="cat <<'# END FLUSSDIAGRAMME ADMIN SETTINGS'\n# BEGIN FLUSSDIAGRAMME ADMIN SETTINGS\nBUILD_JOBS=99\n# END FLUSSDIAGRAMME ADMIN SETTINGS\n"
    path=tmp_path/'local.conf'; path.write_text(source)
    editor=ConfigEditor(path,tmp_path/'dist')
    editor.save(editor.snapshot()['revision'],{'BUILD_JOBS':'2'})
    assert path.read_text().startswith(source)


def test_unknown_engine_does_not_apply_rust_worker_limit_before_evaluation(tmp_path):
    path=tmp_path/'local.conf'; path.write_text('BUILD_ENGINE=$(printf rust)\nBUILD_JOBS=4\n')
    editor=ConfigEditor(path,tmp_path/'dist')
    snapshot=editor.snapshot()
    assert not any('32 Worker' in w for w in snapshot['warnings'])
    saved=editor.save(snapshot['revision'],{'BUILD_NATIVE_CACHE_MIB':'6144'})
    with pytest.raises(ValueError): editor.save(saved['revision'],{'BUILD_JOBS':'64'})


def test_complex_edit_preserves_crlf(tmp_path):
    path=tmp_path/'local.conf'; original=b'BUILD_OUTPUT="$PWD/dist-x"\r\n# keep\r\n'; path.write_bytes(original)
    editor=ConfigEditor(path,tmp_path/'dist')
    editor.save(editor.snapshot()['revision'],{'BUILD_JOBS':'2'})
    content=path.read_bytes()
    assert content.startswith(original) and b'BUILD_JOBS=2\r\n' in content
    assert b'\n' not in content.replace(b'\r\n',b'')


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


def test_only_native_engine_and_worker_limit():
    assert effective({})['BUILD_JOBS'] == 'auto'
    with pytest.raises(ValueError): validate(effective({'BUILD_ENGINE': 'python'}))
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
        server.regions.fetcher = lambda: [{'value': 'europe/dach', 'label': 'DACH'}]
        client = HTTPConnection('127.0.0.1', server.server_port)
        client.request('GET', '/api/regions')
        response = client.getresponse()
        assert response.status == 200
        assert json.loads(response.read())['regions'] == [{'value': 'europe/dach', 'label': 'DACH'}]
        client.close()
        code, data = call(); assert code == 200
        body = {'revision': data['revision'], 'updates': {'BUILD_JOBS': '2'}}
        assert call(body)[0] == 403
        assert call(body, server.token)[0] == 200
        assert call(body, server.token)[0] == 409
        assert call({**body, 'path': '/tmp/other'}, server.token)[0] == 400
        config.path.unlink()
        code, missing = call()
        assert code == 200 and missing['revision'] is None
        code, created = call({'revision': None, 'updates': {}}, server.token)
        assert code == 200 and created['saved']
        assert config.path.is_file() and created['path'] == str(config.path)
        assert parse(config.path.read_text())[1] == {
            field['key']: field['value'] for field in missing['fields']}
    finally:
        server.shutdown(); server.server_close(); worker.join()


def test_edit_with_crlf_keeps_line_endings_and_inline_comments(tmp_path):
    path = tmp_path / 'local.conf'; path.write_bytes(b'# comment\r\nexport BUILD_JOBS=auto # workers\r\n')
    editor = ConfigEditor(path, tmp_path / 'dist')
    editor.save(editor.snapshot()['revision'], {'BUILD_JOBS': '2'})
    assert path.read_bytes() == (b'# comment\r\nexport BUILD_JOBS=2 # workers\r\n'
        + f'BUILD_OUTPUT={shlex.quote(str(tmp_path / "dist"))}\r\n'.encode())


def test_existing_config_without_output_uses_open_build_and_saves_it(tmp_path):
    path = tmp_path / 'build.local.conf'
    path.write_text('PBF_REGIONS=europe/dach\n')
    editor = ConfigEditor(path, tmp_path / 'dist-dach')
    snapshot = editor.snapshot()
    field = next(field for field in snapshot['fields'] if field['key'] == 'BUILD_OUTPUT')
    assert field['value'] == str(tmp_path / 'dist-dach') and not field['explicit']
    editor.save(snapshot['revision'], {})
    assert parse(path.read_text())[1]['BUILD_OUTPUT'] == str(tmp_path / 'dist-dach')


def test_explicit_mismatched_output_is_preserved_and_reported(tmp_path):
    path = tmp_path / 'build.local.conf'
    path.write_text('PBF_REGIONS=europe/dach\nBUILD_OUTPUT=dist-germany\n')
    editor = ConfigEditor(path, tmp_path / 'dist-dach')
    snapshot = editor.snapshot()
    assert any('passt nicht' in warning for warning in snapshot['warnings'])
    assert snapshot['build_output'] == str(tmp_path / 'dist-dach')
    assert next(field for field in snapshot['fields'] if field['key'] == 'BUILD_OUTPUT')['value'] == 'dist-germany'
    assert not editor.save(snapshot['revision'], {})['saved']


def test_pbf_inventory_uses_project_root_and_excludes_partial_and_symlink(tmp_path):
    checkout = tmp_path / 'checkout'
    directory = checkout / 'var/pbf'
    directory.mkdir(parents=True)
    (directory / 'dach-latest.osm.pbf').write_bytes(b'local PBF')
    (directory / 'france-latest.osm.pbf').touch()
    (directory / 'germany-latest.osm.pbf.part.abc').write_bytes(b'partial')
    (directory / 'linked.osm.pbf').symlink_to(directory / 'dach-latest.osm.pbf')
    (directory / 'directory.osm.pbf').mkdir()
    editor = ConfigEditor(tmp_path / 'private/local.conf', tmp_path / 'dist-dach', project_root=checkout)
    snapshot = editor.snapshot()
    assert snapshot['pbf_directory'] == str(directory)
    assert [(row['name'], row['bytes']) for row in snapshot['pbf_files']] == [
        ('dach-latest.osm.pbf', 9), ('france-latest.osm.pbf', 0)]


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
    assert not list(config.path.parent.glob('*.admin-backup-*'))


def test_partial_backup_write_is_discarded(config, monkeypatch):
    original = config.path.read_bytes()
    create = tempfile.NamedTemporaryFile

    def incomplete_file(**kwargs):
        stream = create(**kwargs)
        write = stream.write

        def partial_write(data):
            write(data[:5])
            stream.flush()
            raise OSError(errno.ENOSPC, 'No space left on device')

        stream.write = partial_write
        return stream

    monkeypatch.setattr(tempfile, 'NamedTemporaryFile', incomplete_file)
    with pytest.raises(OSError, match='No space'):
        config.save(config.snapshot()['revision'], {'BUILD_JOBS': '2'})
    assert config.path.read_bytes() == original
    assert set(config.path.parent.iterdir()) == {config.path, config.path.with_name(config.path.name + '.admin.lock')}


@pytest.mark.parametrize('failure', ['first_sync', 'second_sync', 'backup_link', 'replace'])
def test_failed_save_preserves_three_backups_and_leaves_no_temporary_files(config, monkeypatch, failure):
    for value in ('2', '3', '4'):
        config.save(config.snapshot()['revision'], {'BUILD_JOBS': value})
    directory = config.path.parent
    before = {p: p.read_bytes() for p in directory.iterdir()}
    backups = set(directory.glob('*.admin-backup-*'))
    assert len(backups) == 3
    revision = config.snapshot()['revision']
    sync = os.fsync
    calls = 0

    def full(*args):
        raise OSError(errno.ENOSPC, 'No space left on device')

    def check_sync(fd):
        nonlocal calls
        calls += 1
        assert set(directory.glob('*.admin-backup-*')) == backups
        if calls == (1 if failure == 'first_sync' else 2):
            full()
        sync(fd)

    with monkeypatch.context() as patch:
        if failure.endswith('_sync'):
            patch.setattr(os, 'fsync', check_sync)
        else:
            patch.setattr(os, 'link' if failure == 'backup_link' else 'replace', full)
        with pytest.raises(OSError, match='No space'):
            config.save(revision, {'BUILD_JOBS': '5'})
    assert {p: p.read_bytes() for p in directory.iterdir()} == before

    result = config.save(revision, {'BUILD_JOBS': '5'})
    assert Path(result['backup']).read_bytes() == before[config.path]
    assert sorted(parse(p.read_text())[1]['BUILD_JOBS'] for p in directory.glob('*.admin-backup-*')) == ['2', '3', '4']


def test_dated_backup_rotation_keeps_three_private_versions(config):
    import re
    legacy = config.path.with_name(config.path.name + '.admin-backup-legacy')
    legacy.write_text('old backup')
    os.utime(legacy, (0, 0))
    target = config.path.parent / 'unrelated.txt'
    target.write_text('keep')
    link = config.path.with_name(config.path.name + '.admin-backup-link')
    link.symlink_to(target)
    for value in range(2, 7):
        config.save(config.snapshot()['revision'], {'BUILD_JOBS': str(value)})
    backups = [p for p in config.path.parent.iterdir()
               if p.name.startswith(config.path.name + '.admin-backup-') and not p.is_symlink()]
    assert len(backups) == 3 and not legacy.exists()
    assert link.is_symlink() and target.read_text() == 'keep'
    assert sorted(parse(p.read_text())[1]['BUILD_JOBS'] for p in backups) == ['3', '4', '5']
    for backup in backups:
        assert stat_mode(backup) == 0o600
        assert re.search(r'T[0-9]{2}:[0-9]{2}:[0-9]{2}[.][0-9]{6}Z-', backup.name)
    names = {p.name for p in backups}
    assert not config.save(config.snapshot()['revision'], {})['saved']
    assert names == {p.name for p in config.path.parent.iterdir()
                     if p.name.startswith(config.path.name + '.admin-backup-') and not p.is_symlink()}


def test_backup_cleanup_failure_reports_saved_file_with_warning(config, monkeypatch):
    def fail():
        raise OSError('fixture cleanup failure')
    monkeypatch.setattr(config, 'trim_backups', fail)
    result = config.save(config.snapshot()['revision'], {'BUILD_JOBS': '2'})
    assert result['saved'] and parse(config.path.read_text())[1]['BUILD_JOBS'] == '2'
    assert any('fixture cleanup failure' in warning for warning in result['warnings'])


@pytest.mark.parametrize('selection', ['default', 'explicit', 'environment'])
def test_console_uses_configured_output_when_flag_omitted(tmp_path, monkeypatch, selection):
    from flussdiagramme import admin_console

    monkeypatch.delenv('FLUSSDIAGRAMME_CONFIG', raising=False)
    root = tmp_path / 'checkout'
    config_path = root / 'config/build.local.conf'
    args = ['--project-root', str(root), '--no-browser']
    if selection == 'explicit':
        config_path = tmp_path / 'custom.conf'
        args += ['--config', str(config_path)]
    elif selection == 'environment':
        config_path = tmp_path / 'environment.conf'
        monkeypatch.setenv('FLUSSDIAGRAMME_CONFIG', str(config_path))
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text("BUILD_OUTPUT='dist configured'\n", encoding='utf-8')

    def stop(project, jobs, *args, config, **kwargs):
        assert config.path == config_path
        assert project.root == root / 'dist configured'
        raise KeyboardInterrupt

    monkeypatch.setattr(admin_console, 'AdminServer', stop)
    admin_console.main(args)
    assert (root / 'dist configured').is_dir()


def test_console_requests_explicit_output_for_dynamic_config(tmp_path, monkeypatch, capsys):
    from flussdiagramme import admin_console

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('FLUSSDIAGRAMME_CONFIG', raising=False)
    Path('config').mkdir()
    Path('config/build.local.conf').write_text('BUILD_OUTPUT="$(touch executed; echo dist-dach)"\n')
    with pytest.raises(SystemExit) as exc:
        admin_console.main(['--no-browser'])
    assert exc.value.code == 1
    assert '--output angeben' in capsys.readouterr().err
    assert not Path('executed').exists()
    assert not Path('dist-germany').exists()


def test_saved_output_switches_project_and_job_directory(tmp_path, monkeypatch):
    from flussdiagramme import admin_console

    def exercise(server):
        previous = server.jobs
        revision = server.config.snapshot()['revision']
        token = server.token
        updates = {'BUILD_OUTPUT': 'dist-europe'}
        with previous.condition:
            previous.jobs['busy'] = {'status': 'queued'}
            try:
                with pytest.raises(ValueError, match='Ordnerwechsel'):
                    server.save_config(revision, updates)
            finally:
                del previous.jobs['busy']
        assert server.config.snapshot()['revision'] == revision
        assert server.jobs is previous
        result = server.save_config(revision, updates)
        assert result['output_changed']
        assert server.token != token
        assert previous.file_lock.closed
        assert server.project.root == tmp_path / 'dist-europe'
        assert server.jobs.project is server.project
        assert server.jobs.directory == tmp_path / 'var/tmp/admin/dist-europe'
        settings, _ = server.jobs.build_configuration('incremental')
        assert settings['BUILD_OUTPUT'] == result['build_output'] == str(tmp_path / 'dist-europe')
        server.save_config(result['revision'], {'BUILD_OUTPUT': 'dist-dach'})
        assert server.jobs.directory == previous.directory
        # The file already points to another build, e.g. after a previous session.
        saved = server.config.save(server.config.snapshot()['revision'], updates)
        result = server.save_config(saved['revision'], {})
        assert result['output_changed'] and not result['saved']
        assert server.project.root == tmp_path / 'dist-europe'

    monkeypatch.delenv('FLUSSDIAGRAMME_CONFIG', raising=False)
    monkeypatch.setattr(AdminServer, 'serve_forever', exercise)
    admin_console.main(['--project-root', str(tmp_path), '--output', str(tmp_path / 'dist-dach'),
                        '--no-browser', '--port', '0'])
