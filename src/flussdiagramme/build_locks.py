"""Output-specific lock paths shared with the Rust build supervisor."""
from contextlib import contextmanager, ExitStack
import fcntl
from hashlib import sha256


def build_lock_paths(root, *, create=True):
    parent = root.parent.resolve()
    key = sha256(str(parent / root.name).encode()).hexdigest()
    directory = parent
    # A rollback must never remove its own lock directory.
    if root.name != 'var':
        for component in ('var', 'locks'):
            directory /= component
            if create:
                directory.mkdir(exist_ok=True)
            if directory.is_symlink():
                raise ValueError(f'Build-Sperrverzeichnis darf kein Symlink sein: {directory}')
    # The wrapper spans cleanup, the native supervisor and postprocessing.
    # Rust must be able to acquire its own two locks inside that interval.
    return (directory / f'.native-run-wrapper-{key}.lock',
            directory / f'.native-run-{key}.lock', root / '.native-build.lock')


@contextmanager
def lock_files(paths, *, exclusive):
    with ExitStack() as stack:
        for path in paths:
            if path.is_symlink():
                raise ValueError('Build-Sperre darf kein Symlink sein')
            stream = stack.enter_context(path.open('a+b'))
            try:
                fcntl.flock(stream, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Der Build wird gerade verwendet. Auftrag später erneut starten.') from None
        yield


def build_lock(root, exclusive=False):
    return lock_files(build_lock_paths(root), exclusive=exclusive)


if __name__ == '__main__':
    # Keep all lock descriptors in the parent even if rsync closes inherited FDs.
    from pathlib import Path
    import subprocess
    import sys

    try:
        site = Path(sys.argv[1]).resolve(strict=True)
        root = site.parent if site.name == 'site' else site
        with build_lock(root):
            index = site / 'web-index.json'
            if not index.is_file() or not index.stat().st_size or not (site / 'rivers').is_dir():
                sys.exit(f'Fehler: {site} enthält keinen vorbereiteten Build.')
            status = subprocess.run(['rsync', *sys.argv[2:]]).returncode
            sys.exit(status if status >= 0 else 128 - status)
    except (OSError, ValueError) as error:
        sys.exit(f'Fehler: {error}')
