"""Single-line terminal progress, with plain and throttled redirected output."""
import os
import codecs
import re
import select
import shutil
import sys
import time


class ProgressWriter:
    def __init__(self, stream=None, *, quiet=False, verbose=False, relay=None,
                 clock=time.monotonic, upload=False):
        self.stream = sys.stdout if stream is None else stream
        self.quiet, self.verbose, self.clock = quiet, verbose, clock
        self.relay = os.environ.get('FLUSSDIAGRAMME_PROGRESS_RELAY') == '1' if relay is None else relay
        self.terminal = self.stream.isatty() and os.environ.get('TERM') != 'dumb'
        self.width = 0
        self.upload = upload
        self.upload_status = None
        self.last = {}

    def __call__(self, message):
        if self.quiet:
            return
        message = message.rstrip('\n')
        match = re.match(r'^(GKZ-Prüfung:|Rust: processed|NLWKN:) (\d+)(?:/(\d+))?\b', message)
        diff_progress = message.startswith('Diff ab #')
        curl_progress = re.match(r'^\s*\d+\s+\S+\s+\d+\s+\S+\s+\d+\s+', message)
        rsync_progress = re.match(r'^\s*\S+\s+\d+%\s+\S+/s\s+\S+', message)
        file_list = re.fullmatch(r'\s*([\d,.]+) files\.\.\.\s*', message)
        finished_check = bool(rsync_progress and 'to-chk=0/' in message)
        compact = message.strip()
        if file_list and not self.verbose:
            message = f'Dateiliste · {file_list[1]} Einträge erfasst'
            compact = f'Dateiliste · {file_list[1]}'
        if self.upload and rsync_progress and not self.verbose:
            # progress2 reports bytes against the whole tree, even when most
            # files match. Only to-chk (not ir-chk) has a stable denominator.
            check = re.search(r'to-chk=(\d+)/(\d+)', message)
            if check:
                remaining, total = map(int, check.groups())
                if 0 <= remaining <= total and total:
                    done = total - remaining
                    size, _, rate, *_ = message.split()
                    compact = f'Abgleich {done * 100 // total}% · {done}/{total}'
                    message = f'{compact} Einträge · {size} · {rate}'
        waiting = self.upload and re.fullmatch(r'Upload · seit (\d+) s keine neue rsync-Meldung', message)
        if (match or diff_progress or curl_progress or rsync_progress or file_list or waiting) and not self.verbose:
            if self.terminal:
                # Leave one column free to avoid wrapping the progress line.
                limit = max(1, shutil.get_terminal_size().columns - 1)
                if self.upload and (file_list or rsync_progress):
                    self.upload_status = (message.strip(), compact)
                elif waiting and self.upload_status:
                    full, short = self.upload_status
                    suffix = f' · seit {waiting[1]} s ohne Meldung'
                    if len(full + suffix) <= limit:
                        message = full + suffix
                    elif len(short + suffix) <= limit:
                        message = short + suffix
                    else:
                        suffix = f' · +{waiting[1]} s'
                        minimal = short.split(' · ')[0] if short.startswith('Abgleich ') else short
                        message = short + suffix if len(short + suffix) <= limit else minimal + suffix
                        if len(message) > limit:
                            message = short
                text = message[:limit]
                self.stream.write('\r' + text.ljust(min(self.width, limit)) + '\r')
                self.width = len(text)
                self.stream.flush()
                return
            now = self.clock()
            key = match[1] if match else 'curl'
            if diff_progress:
                key = 'pbf-diff'
            elif rsync_progress:
                key = 'rsync'
            elif file_list:
                key = 'flist'
            elif waiting:
                key = 'waiting'
            complete = bool(match and match[2] == match[3]) or finished_check
            if finished_check and self.upload:
                key = 'rsync-final'
                complete = False
            previous = self.last.get(key)
            interval = {'pbf-diff': 15, 'rsync': 5, 'rsync-final': 5, 'flist': 5, 'waiting': 10}.get(key, 60)
            if not self.relay and previous is not None and now - previous < interval and not complete:
                return
            self.last[key] = now
        self.close()
        print(message, file=self.stream, flush=True)

    def close(self):
        if self.width:
            self.stream.write('\n')
            self.stream.flush()
            self.width = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def progress_lines(stream, *, idle=None):
    """Yield CR updates immediately, including before a following LF arrives."""
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    pending = ''
    after_cr = False
    while True:
        if idle is not None and not select.select([stream], [], [], 10)[0]:
            idle()
            continue
        chunk = stream.read1(8192)
        text = decoder.decode(chunk, final=not chunk)
        for character in text:
            if character == '\n' and after_cr:
                after_cr = False
                continue
            after_cr = character == '\r'
            if character in '\r\n':
                if pending or character == '\n':
                    yield pending + '\n'
                pending = ''
            else:
                pending += character
        if not chunk:
            break
    if pending:
        yield pending + '\n'


def tee(log_path, *, verbose=False, compact_pbf=False, upload=False):
    """Notification pipeline: render on the terminal, retain plain log lines."""
    with open(log_path, 'w', encoding='utf-8') as log, ProgressWriter(relay=False, verbose=verbose, upload=upload) as display:
        compared = False
        last_update = time.monotonic()

        def waiting():
            seconds = int(time.monotonic() - last_update)
            display(f'Upload · seit {seconds} s keine neue rsync-Meldung')

        if upload:
            display('Upload · Verbindung und Dateiabgleich werden vorbereitet …')
        for line in progress_lines(sys.stdin.buffer, idle=waiting if upload else None):
            last_update = time.monotonic()
            log.write(line)
            log.flush()
            # Keep the result for Apprise, but avoid repeating the two equal revisions.
            if not (compared and line.startswith('Unverändert: ')):
                display(line)
            compared = compact_pbf and line.startswith('Neu    ')


if __name__ == '__main__':
    try:
        tee(sys.argv[1], verbose='--verbose' in sys.argv[2:],
            compact_pbf='--compact-pbf' in sys.argv[2:], upload='--upload' in sys.argv[2:])
    except KeyboardInterrupt:
        raise SystemExit(130)
