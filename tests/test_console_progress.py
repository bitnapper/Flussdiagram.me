import io

import pytest

from flussdiagramme.console_progress import ProgressWriter, tee


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize('lines', [
    ('GKZ-Prüfung: 45000/122729 Gewässer …', 'GKZ-Prüfung: 46000/122729 Gewässer …'),
    ('Diff ab #5017 · 15 s · noch keine Ausgabedaten', 'Diff ab #5017 · 30 s · 152.2 MiB geschrieben'),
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


def test_upload_counts_checked_entries_even_when_no_files_change():
    stream = io.StringIO()
    now = [0]
    with ProgressWriter(stream, clock=lambda: now[0], upload=True) as progress:
        progress(' 100 files...')
        progress(' 0B 0% 0B/s 0:00:00 (xfr#0, to-chk=90/100)')
        now[0] = 5
        progress(' 0B 0% 0B/s 0:00:00 (xfr#0, to-chk=45/100)')
        progress(' 0B 0% 0B/s 0:00:00 (xfr#0, to-chk=0/100)')
    output = stream.getvalue()
    assert '100 Einträge erfasst' in output
    assert 'Abgleich 10% · 10/100' in output
    assert 'Abgleich 55% · 55/100' in output
    assert 'Abgleich 100% · 100/100' in output


def test_upload_idle_notice_keeps_partial_lines_and_raw_log(tmp_path, monkeypatch):
    notices = iter([True, False, True, True])
    monkeypatch.setattr('select.select', lambda *args: ([1] if next(notices) else [], [], []))
    chunks = iter([b' 100 fi', b'les...\r', b''])
    monkeypatch.setattr('sys.stdin', io.TextIOWrapper(io.BytesIO()))
    monkeypatch.setattr('sys.stdin.buffer.read1', lambda size: next(chunks))
    stream = io.StringIO()
    monkeypatch.setattr('sys.stdout', stream)
    log = tmp_path / 'log'
    tee(log, upload=True)
    assert 'keine neue rsync-Meldung' in stream.getvalue()
    assert '100 Einträge erfasst' in stream.getvalue()
    assert log.read_text() == ' 100 files...\n'


@pytest.mark.parametrize('columns, expected', [
    (100, 'Abgleich 55% · 55/100 Einträge · 1M · 2MB/s · seit 130 s ohne Meldung'),
    (32, 'Abgleich 55% · 55/100 · +130 s'),
    (24, 'Abgleich 55% · +130 s'),
])
def test_upload_idle_preserves_terminal_status(monkeypatch, columns, expected):
    monkeypatch.setenv('TERM', 'xterm')
    monkeypatch.setenv('COLUMNS', str(columns))
    stream = Terminal()
    with ProgressWriter(stream, upload=True) as progress:
        progress(' 1M 1% 2MB/s 0:00:00 (xfr#1, to-chk=45/100)')
        for seconds in (10, 130):
            progress(f'Upload · seit {seconds} s keine neue rsync-Meldung')
        assert stream.getvalue().split('\r')[-2].rstrip() == expected
        progress(' 2M 2% 2MB/s 0:00:00 (xfr#2, to-chk=0/100)')
        assert stream.getvalue().split('\r')[-2].startswith('Abgleich 100%')
        assert all(len(line) < columns for line in stream.getvalue().split('\r'))
