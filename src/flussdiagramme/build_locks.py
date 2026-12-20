"""Output-specific lock paths shared with the Rust build supervisor."""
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
    return directory / f'.native-run-{key}.lock', root / '.native-build.lock'
