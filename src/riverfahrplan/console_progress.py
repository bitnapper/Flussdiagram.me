"""Single-line terminal progress, with plain and throttled redirected output."""
import os
import re
import shutil
import sys
import time


class ProgressWriter:
    def __init__(self, stream=None, *, quiet=False, verbose=False, relay=None,
                 clock=time.monotonic):
        self.stream = sys.stdout if stream is None else stream
        self.quiet, self.verbose, self.clock = quiet, verbose, clock
        self.relay = os.environ.get('RIVERFAHRPLAN_PROGRESS_RELAY') == '1' if relay is None else relay
        self.terminal = self.stream.isatty() and os.environ.get('TERM') != 'dumb'
        self.width = 0
        self.last = {}

    def __call__(self, message):
        if self.quiet:
            return
        message = message.rstrip('\n')
        match = re.match(r'^(GKZ-Prüfung:|Rust: processed|NLWKN:) (\d+)(?:/(\d+))?\b', message)
        if match and not self.verbose:
            if self.terminal:
                # Leave one column free to avoid wrapping the progress line.
                text = message[:max(1, shutil.get_terminal_size().columns - 1)]
                self.stream.write('\r' + text + ' ' * max(0, self.width - len(text)) + '\r')
                self.width = len(text)
                self.stream.flush()
                return
            now = self.clock()
            previous = self.last.get(match[1])
            if not self.relay and previous is not None and now - previous < 60 and match[2] != match[3]:
                return
            self.last[match[1]] = now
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


def tee(log_path, *, verbose=False):
    """Notification pipeline: render on the terminal, retain plain log lines."""
    with open(log_path, 'w', encoding='utf-8') as log, ProgressWriter(relay=False, verbose=verbose) as display:
        for line in sys.stdin:
            log.write(line)
            log.flush()
            display(line)


if __name__ == '__main__':
    try:
        tee(sys.argv[1], verbose='--verbose' in sys.argv[2:])
    except KeyboardInterrupt:
        raise SystemExit(130)
