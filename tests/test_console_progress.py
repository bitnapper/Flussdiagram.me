import io

import pytest

from flussdiagramme.console_progress import ProgressWriter, tee


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize('lines', [
    ('GKZ-Prüfung: 45000/122729 Gewässer …', 'GKZ-Prüfung: 46000/122729 Gewässer …'),
    ('NLWKN: 1000 Datensätze geladen …', 'NLWKN: 2000 Datensätze geladen …'),
    ('        1,234   1%    2.50MB/s    0:00:25', '       12,345  12%    3.00MB/s    0:00:20'),
])
def test_terminal_replaces_line_and_finishes_before_normal_output(monkeypatch, lines):
    monkeypatch.setenv('TERM', 'xterm')
    stream = Terminal()
    with ProgressWriter(stream) as progress:
        for line in lines:
            progress(line)
        assert '\n' not in stream.getvalue()
        progress('Fehler: failed')
    assert stream.getvalue().count('\n') == 2
    assert '\r\nFehler: failed\n' in stream.getvalue()


def test_terminal_line_is_closed_on_exception(monkeypatch):
    monkeypatch.setenv('TERM', 'xterm')
    stream = Terminal()
    with pytest.raises(RuntimeError), ProgressWriter(stream) as progress:
        progress('GKZ-Prüfung: 1/10 Gewässer …')
        raise RuntimeError('failure')
    assert stream.getvalue().endswith('\n')


def test_redirected_output_is_plain_throttled_and_keeps_final_and_errors():
    stream = io.StringIO()
    now = [0]
    with ProgressWriter(stream, relay=False, clock=lambda: now[0]) as progress:
        progress('GKZ-Prüfung: 1/10 Gewässer …')
        progress('GKZ-Prüfung: 2/10 Gewässer …')
        now[0] = 61
        progress('GKZ-Prüfung: 3/10 Gewässer …')
        progress('GKZ-Prüfung: 10/10 Gewässer …')
        progress('Fehler: failure')
    text = stream.getvalue()
    assert '2/10' not in text
    assert all(value in text for value in ['1/10', '3/10', '10/10', 'Fehler: failure'])
    assert '\r' not in text and '\x1b' not in text


def test_tee_updates_terminal_but_logs_plain_lines(tmp_path, monkeypatch):
    monkeypatch.setenv('TERM', 'xterm')
    stream = Terminal()
    lines = 'GKZ-Prüfung: 1/10 Gewässer …\nGKZ-Prüfung: 2/10 Gewässer …\nDone\n'
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(lines.encode('utf-8')),encoding='utf-8'))
    monkeypatch.setattr('sys.stdout', stream)
    log = tmp_path/'log'
    tee(log)
    assert log.read_text() == lines
    assert '\r' in stream.getvalue() and stream.getvalue().count('\n') == 2


def test_tee_handles_rsync_carriage_returns(tmp_path, monkeypatch):
    lines = [
        '        1,234   1%    2.50MB/s    0:00:25',
        '       12,345  12%    3.00MB/s    0:00:20',
        '       23,456  23%    3.00MB/s    0:00:03 (xfr#2, to-chk=0/4)',
    ]
    raw = ('\r' + '\r'.join(lines) + '\r\nDone\n').encode()
    stream = io.StringIO()
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO(raw)))
    monkeypatch.setattr('sys.stdout', stream)
    log = tmp_path / 'log'
    tee(log)
    assert log.read_text().splitlines() == [*lines, 'Done']
    assert stream.getvalue().splitlines() == [lines[0], lines[-1], 'Done']


@pytest.mark.parametrize('options', [{'verbose': True}, {'relay': True}])
def test_verbose_or_relay_keeps_every_line(options):
    stream = io.StringIO()
    with ProgressWriter(stream, **options) as progress:
        progress('GKZ-Prüfung: 1/10 Gewässer …')
        progress('GKZ-Prüfung: 2/10 Gewässer …')
    assert stream.getvalue().count('\n') == 2 and '\r' not in stream.getvalue()


def test_quiet_has_no_progress():
    stream = io.StringIO()
    with ProgressWriter(stream, quiet=True) as progress:
        progress('GKZ-Prüfung: 1/10 Gewässer …')
    assert not stream.getvalue()
