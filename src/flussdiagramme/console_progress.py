"""Single-line terminal progress, with plain and throttled redirected output."""
import os
import codecs
import re
import shutil
import sys
import time


class ProgressWriter:
    def __init__(self, stream=None, *, quiet=False, verbose=False, relay=None,
                 clock=time.monotonic):
        self.stream = sys.stdout if stream is None else stream
        self.quiet, self.verbose, self.clock = quiet, verbose, clock
        self.relay = os.environ.get('FLUSSDIAGRAMME_PROGRESS_RELAY') == '1' if relay is None else relay
        self.terminal = self.stream.isatty() and os.environ.get('TERM') != 'dumb'
        self.width = 0
        self.last = {}

    def __call__(self, message):
        if self.quiet:
            return
        message = message.rstrip('\n')
        match = re.match(r'^(GKZ-Prüfung:|Rust: processed|NLWKN:) (\d+)(?:/(\d+))?\b', message)
        curl_progress = re.match(r'^\s*\d+\s+\S+\s+\d+\s+\S+\s+\d+\s+', message)
        rsync_progress = re.match(r'^\s*\S+\s+\d+%\s+\S+/s\s+\S+', message)
        if (match or curl_progress or rsync_progress) and not self.verbose:
            if self.terminal:
                # Leave one column free to avoid wrapping the progress line.
                text = message[:max(1, shutil.get_terminal_size().columns - 1)]
                self.stream.write('\r' + text + ' ' * max(0, self.width - len(text)) + '\r')
                self.width = len(text)
                self.stream.flush()
                return
            now = self.clock()
            key = match[1] if match else 'rsync' if rsync_progress else 'curl'
            complete = bool((match and match[2] == match[3])
                            or (rsync_progress and 'to-chk=0/' in message))
            previous = self.last.get(key)
            if not self.relay and previous is not None and now - previous < 60 and not complete:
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


def progress_lines(stream):
    """Yield CR updates immediately, including before a following LF arrives."""
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    pending = ''
    after_cr = False
    while True:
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


def tee(log_path, *, verbose=False, compact_pbf=False):
    """Notification pipeline: render on the terminal, retain plain log lines."""
    with open(log_path, 'w', encoding='utf-8') as log, ProgressWriter(relay=False, verbose=verbose) as display:
        compared = False
        for line in progress_lines(sys.stdin.buffer):
            log.write(line)
            log.flush()
            # Keep the result for Apprise, but avoid repeating the two equal revisions.
            if not (compared and line.startswith('Unverändert: ')):
                display(line)
            compared = compact_pbf and line.startswith('Neu    ')


if __name__ == '__main__':
    try:
        tee(sys.argv[1], verbose='--verbose' in sys.argv[2:], compact_pbf='--compact-pbf' in sys.argv[2:])
    except KeyboardInterrupt:
        raise SystemExit(130)
