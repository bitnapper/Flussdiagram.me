import json
import os
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).parents[1] / "scripts" / "notify-job.sh"


def test_pbf_notification_excludes_curl_progress_and_reports_results(tmp_path):
    output = '  % Total    % Received\n' + '\r  12  345M    0  123M' * 100
    output += '\nAktualisiert: dach-latest.osm.pbf\nUnverändert: france-latest.osm.pbf\n'
    result, notification = run_notified(tmp_path, [
        '--label', 'PBF-Update', '--pbf-summary', '--', sys.executable, '-c',
        f'print({output!r})',
    ])
    assert result.returncode == 0
    assert 'PBF-Update erfolgreich' in notification
    assert '1 aktualisiert, 1 unverändert.' in notification
    assert 'dach-latest.osm.pbf' in notification
    assert 'france-latest.osm.pbf' in notification
    assert 'Laufzeit:' in notification
    assert '% Total' not in notification and '345M' not in notification
    assert len(notification) < 400


def test_pbf_notification_reports_last_error_and_completed_downloads(tmp_path):
    output = 'Aktualisiert: dach-latest.osm.pbf\n\r  0  999M\rcurl: (28) Operation timed out\n'
    result, notification = run_notified(tmp_path, [
        '--label', 'PBF-Update', '--pbf-summary', '--', sys.executable, '-c',
        f'import sys; print({output!r}); sys.exit(28)',
    ])
    assert result.returncode == 28
    assert 'fehlgeschlagen (Exit 28)' in notification
    assert '1 aktualisiert, 0 unverändert.' in notification
    assert 'curl: (28) Operation timed out' in notification
    assert '999M' not in notification


def test_pbf_notification_bounds_file_list_and_handles_unknown_failure(tmp_path):
    output = ''.join(f'Unverändert: region-{i}.osm.pbf\n' for i in range(20))
    result, notification = run_notified(tmp_path, [
        '--label', 'PBF-Update', '--pbf-summary', '--', sys.executable, '-c',
        f'import sys; print({output!r}); sys.exit(1)',
    ])
    assert result.returncode == 1
    assert '0 aktualisiert, 20 unverändert.' in notification
    assert '(+15 weitere)' in notification
    assert 'Details in der Konsolenausgabe' in notification
    assert 'region-19' not in notification


def run_notified(tmp_path, arguments, *, apprise_status=0, merged=False):
    mock = tmp_path / "apprise"
    mock.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTIFICATION_LOG"\n'
                    + f'exit {apprise_status}\n')
    mock.chmod(0o755)
    notification = tmp_path / "notification.txt"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
           "NOTIFICATION_LOG": str(notification)}
    result = subprocess.run(
        ["bash", str(SCRIPT), *arguments], env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merged else subprocess.PIPE, text=True,
    )
    return result, notification.read_text() if notification.exists() else ""


def test_notifier_reports_success_and_failure_without_losing_exit_status(tmp_path):
    success, notification = run_notified(
        tmp_path, ["--label", "Upload", "--", sys.executable, "-c",
                   "print('3 files transferred')"],
    )
    assert success.returncode == 0
    assert "Upload erfolgreich" in notification
    assert "--verbose" in notification.splitlines()
    assert "3 files transferred" in notification

    failure, notification = run_notified(
        tmp_path, ["--label", "Upload", "--", sys.executable, "-c",
                   "import sys; print('connection refused'); sys.exit(7)"],
    )
    assert failure.returncode == 7
    assert "Upload fehlgeschlagen (Exit 7)" in notification
    assert "connection refused" in notification


def test_notifier_requires_a_fresh_report_and_mentions_partial_build(tmp_path):
    report = tmp_path / "build-report.json"
    report.write_text(json.dumps({"summary": {
        "rendered_rivers": 3, "failed_rivers": 2, "requested_rivers": 5,
    }}))
    stale, notification = run_notified(
        tmp_path, ["--label", "Build", "--report", str(report), "--",
                   sys.executable, "-c", "print('done')"],
    )
    assert stale.returncode == 1
    assert "nicht neu geschrieben" in stale.stderr
    assert "Build fehlgeschlagen" in notification

    fresh, notification = run_notified(
        tmp_path, ["--label", "Build", "--report", str(report), "--",
                   sys.executable, "-c",
                   "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])",
                   str(report), report.read_text()],
    )
    assert fresh.returncode == 0
    assert "Build mit 2 Gewässerfehlern" in notification
    assert fresh.stdout.splitlines()[-1] == "Abschluss: Build mit 2 Gewässerfehlern"
    assert "3 neu gebaut, 0 wiederverwendet" in notification


def test_incremental_notification_reports_reuse_and_slowest_phase(tmp_path):
    report=tmp_path/'build-report.json'
    data={'summary':{'rendered_rivers':5,'newly_rendered_rivers':2,'reused_rivers':3,'failed_rivers':1,'requested_rivers':6},
          'cleanup':{'removed':8,'freed_bytes':8192,'skipped':0},
          'slowest_phase':{'key':'index_seconds','name':'Nachbarschaftsindex','seconds':12.34}}
    result,notification=run_notified(tmp_path,['--label','Build','--report',str(report),'--',sys.executable,'-c',
        'import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])',str(report),json.dumps(data)])
    assert result.returncode==0
    assert '2 neu gebaut, 3 wiederverwendet, 1 Fehler, 6 verarbeitet' in notification
    assert 'Nachbarschaftsindex (12.3 s)' in notification
    assert '8 Verzeichnisse entfernt, 8.0 KiB freigegeben' in notification


def test_progress_is_rewritten_through_notification_pipeline(tmp_path):
    import pty
    master, slave = pty.openpty()
    mock = tmp_path/'apprise'
    mock.write_text('#!/bin/sh\nexit 0\n')
    mock.chmod(0o755)
    env = {**os.environ, 'TERM': 'xterm', 'PATH': f'{tmp_path}:{os.environ["PATH"]}'}
    code = 'print("GKZ-Prüfung: 1000/3000 Gewässer …"); print("GKZ-Prüfung: 2000/3000 Gewässer …"); print("Fertig")'
    try:
        result = subprocess.run(['bash', str(SCRIPT), '--label', 'Build', '--', sys.executable, '-c', code],
                                env=env, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, timeout=10)
        # macOS discards unread PTY output when the last slave closes.
        # The child has exited, so only drain bytes already queued.
        os.set_blocking(master, False)
        chunks = []
        while True:
            try:
                chunk = os.read(master, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            chunks.append(chunk)
        text = b''.join(chunks).decode()
        assert result.returncode == 0
        assert '\rGKZ-Prüfung: 1000/3000' in text and '\rGKZ-Prüfung: 2000/3000' in text
        assert text.count('\n') == 3  # progress, Fertig, final job result
        assert text.rstrip().endswith('Abschluss: Build erfolgreich')
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)


def test_relay_emits_carriage_return_before_newline_or_eof(tmp_path):
    import select
    relay = SCRIPT.parents[1] / 'src/flussdiagramme/console_progress.py'
    child = subprocess.Popen([sys.executable, str(relay), str(tmp_path/'log')],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        child.stdin.write(b'first update\r')
        child.stdin.flush()
        assert select.select([child.stdout], [], [], 3)[0], 'CR update was buffered'
        assert os.read(child.stdout.fileno(), 4096) == b'first update\n'
        child.stdin.write(b'\nsecond update\r\nlast update')
        child.stdin.close()
        child.wait(timeout=3)
        assert child.stdout.read() == b'second update\nlast update\n'
        assert (tmp_path/'log').read_text() == 'first update\nsecond update\nlast update\n'
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_curl_progress_rewrites_terminal_line():
    import importlib.util
    import io
    module_path = SCRIPT.parents[1] / 'src/flussdiagramme/console_progress.py'
    spec = importlib.util.spec_from_file_location('progress_check', module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    class Terminal(io.StringIO):
        def isatty(self):
            return True
    stream = Terminal()
    writer = module.ProgressWriter(stream, relay=False)
    writer.terminal = True
    writer('  1  100M  1  1024k  0  0  100k  0  0:10:00')
    writer('  2  100M  2  2048k  0  0  100k  0  0:10:00')
    writer('Aktualisiert: dach-latest.osm.pbf')
    assert stream.getvalue().count('\n') == 2
    assert '\r  1' in stream.getvalue() and '\r  2' in stream.getvalue()


def test_notification_failure_keeps_command_status_and_final_log_result(tmp_path):
    # Match the admin's combined stdout/stderr log; a notification warning must
    # never replace or falsify the actual job result at its end.
    for command_status in (0, 7):
        for notification_status in (0, 13, 127):
            result, _ = run_notified(tmp_path, [
                '--label', 'Build', '--', sys.executable, '-c',
                f'import sys; print("command finished"); sys.exit({command_status})',
            ], apprise_status=notification_status, merged=True)
            assert result.returncode == command_status
            outcome = 'erfolgreich' if command_status == 0 else 'fehlgeschlagen (Exit 7)'
            assert result.stdout.splitlines()[-1] == f'Abschluss: Build {outcome}'
            if notification_status:
                assert f'Apprise-Benachrichtigung fehlgeschlagen (Exit {notification_status})' in result.stdout
                assert 'Auftragsstatus unverändert.' in result.stdout
            else:
                assert 'Apprise-Benachrichtigung fehlgeschlagen' not in result.stdout


def test_report_streaming_skips_nested_records_and_unknown_fields():
    from io import BytesIO
    from flussdiagramme.notification_report import read_report

    class BoundedStream(BytesIO):
        def read(self, size=-1):
            assert 0 <= size <= 65536
            return super().read(size)

        def readinto(self, buffer):
            assert len(buffer) <= 65536
            return super().readinto(buffer)

    rows = [{'summary': {'failed_rivers': 99}, 'nested': [[1], {'a': []}]}] * 5000
    data = {'rivers': rows, 'cache': {'reused': 4, 'details': rows},
            'summary': {'failed_rivers': 0, 'extra': {'rows': rows}},
            'other': {'a': [{'b': 1}]}, 'slowest_phase': None}
    stream = BoundedStream(json.dumps(data).encode())
    assert read_report(stream) == {
        'cache': {'reused': 4}, 'summary': {'failed_rivers': 0}, 'slowest_phase': None,
    }
    assert stream.tell() == len(stream.getbuffer())


def test_notification_rejects_damage_after_valid_summary(tmp_path):
    report = tmp_path / 'build-report.json'
    summary = {'requested_rivers': 1, 'rendered_rivers': 1, 'failed_rivers': 0}
    valid = json.dumps({'summary': summary})
    for broken in (valid[:-1] + ', "rivers": [{}', valid + ' trailing'):
        result, notification = run_notified(tmp_path, [
            '--label', 'Build', '--report', str(report), '--', sys.executable, '-c',
            'import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])',
            str(report), broken,
        ])
        assert result.returncode == 1
        assert 'Build-Report lässt sich nicht auswerten' in result.stderr
        assert 'Build fehlgeschlagen' in notification


def test_report_preserves_large_integers_and_legacy_cache_counts(capsys):
    from io import BytesIO
    from flussdiagramme.notification_report import print_summary, read_report

    data = {'unrelated': [2**80], 'cache': {'reused': 3},
            'summary': {'rendered_rivers': 5, 'failed_rivers': 0, 'requested_rivers': 5}}
    print_summary(read_report(BytesIO(json.dumps(data).encode())))
    assert capsys.readouterr().out == '2 neu gebaut, 3 wiederverwendet, 0 Fehler, 5 verarbeitet\n0\n'
