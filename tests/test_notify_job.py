import json
import os
from pathlib import Path
import subprocess
import sys


SCRIPT = Path(__file__).parents[1] / "scripts" / "notify-job.sh"


def run_notified(tmp_path, arguments):
    mock = tmp_path / "apprise"
    mock.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$NOTIFICATION_LOG"\n')
    mock.chmod(0o755)
    notification = tmp_path / "notification.txt"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
           "NOTIFICATION_LOG": str(notification)}
    result = subprocess.run(
        ["bash", str(SCRIPT), *arguments], env=env, capture_output=True, text=True,
    )
    return result, notification.read_text() if notification.exists() else ""


def test_notifier_reports_success_and_failure_without_losing_exit_status(tmp_path):
    success, notification = run_notified(
        tmp_path, ["--label", "Upload", "--", sys.executable, "-c",
                   "print('3 files transferred')"],
    )
    assert success.returncode == 0
    assert "Upload erfolgreich" in notification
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
    assert "3 neu gebaut, 0 wiederverwendet" in notification


def test_incremental_notification_reports_reuse_and_slowest_phase(tmp_path):
    report=tmp_path/'build-report.json'
    data={'summary':{'rendered_rivers':5,'newly_rendered_rivers':2,'reused_rivers':3,'failed_rivers':1,'requested_rivers':6},
          'slowest_phase':{'key':'index_seconds','name':'Nachbarschaftsindex','seconds':12.34}}
    result,notification=run_notified(tmp_path,['--label','Build','--report',str(report),'--',sys.executable,'-c',
        'import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])',str(report),json.dumps(data)])
    assert result.returncode==0
    assert '2 neu gebaut, 3 wiederverwendet, 1 Fehler, 6 verarbeitet' in notification
    assert 'Nachbarschaftsindex (12.3 s)' in notification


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
        os.close(slave)
        slave = None
        chunks = []
        while True:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            chunks.append(chunk)
        text = b''.join(chunks).decode()
        assert result.returncode == 0
        assert '\rGKZ-Prüfung: 1000/3000' in text and '\rGKZ-Prüfung: 2000/3000' in text
        assert text.count('\n') == 2  # one completed progress line, then Fertig
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)
