"""Subprocess checks for live progress and bounded diagnostic retention."""
import builtins
import json
import sys

import pytest

from flussdiagramme import regional_native_cli


def test_progress_arrives_before_worker_can_exit(tmp_path, monkeypatch, capsys):
    acknowledgement = tmp_path/'ack'
    def display(*args, **kwargs):
        builtins.print(*args, **kwargs)
        if args and 'selection ready' in args[0]:
            acknowledgement.write_text('seen')
    monkeypatch.setattr(regional_native_cli, 'print', display, raising=False)
    program = '''
import json, pathlib, sys, time
ack = pathlib.Path(sys.argv[1])
print('selection ready: 100002 targets', file=sys.stderr, flush=True)
deadline = time.monotonic() + 5
while not ack.exists() and time.monotonic() < deadline:
    time.sleep(.01)
print(json.dumps({'progress_seen_before_exit': ack.exists()}))
sys.exit(0 if ack.exists() else 1)
'''
    result = regional_native_cli._run_native([sys.executable, '-c', program, str(acknowledgement)], False)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {'progress_seen_before_exit': True}
    captured = capsys.readouterr()
    assert captured.out == ''
    assert '100002 targets' in captured.err


@pytest.mark.parametrize('quiet', [False, True])
def test_stderr_tail_is_bounded_and_stdout_stays_json(quiet, capsys):
    program = "import sys; [print(f'line {i}', file=sys.stderr) for i in range(300)]; print('{}'); sys.exit(1)"
    result = regional_native_cli._run_native([sys.executable, '-c', program], quiet)
    assert result.returncode == 1 and json.loads(result.stdout) == {}
    assert len(result.stderr.splitlines()) == 200
    assert result.stderr.startswith('line 100\n') and result.stderr.endswith('line 299\n')
    captured = capsys.readouterr()
    assert captured.out == ''
    assert len(captured.err.splitlines()) == (0 if quiet else 300)
