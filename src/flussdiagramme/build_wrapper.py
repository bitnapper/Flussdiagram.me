"""Run the regional command under an output-specific lock, including full cleanup."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build_locks import build_lock_paths, lock_files
from .seo_reuse import link_pages


def validate_cleanup(root):
    project = Path(__file__).resolve().parents[2]
    if not root.is_dir() or not root.match('dist-?*') or root.parent != project:
        raise ValueError(f'Cleanup nur für dist-*-Verzeichnisse direkt im Projekt erlaubt: {root}')


def cleanup(root, native_paths, stack, env):
    # The outer native lock stays outside the tree even while the inner
    # lock file is removed. Rust expects an empty directory on a fresh build.
    supervisor, inner = native_paths
    with lock_files([supervisor], exclusive=True):
        if root.is_symlink():
            raise ValueError(f'Cleanup-Ziel darf kein Symlink sein: {root}')
        if not root.exists():
            return
        validate_cleanup(root)
        if not (root / 'build-report.json').is_file() and not (root / 'web-index.json').is_file():
            if any(root.iterdir()):
                raise ValueError(f'Cleanup-Ziel enthält keinen erkennbaren Build: {root}')
            return
        with lock_files([inner], exclusive=True):
            if (root / 'site/rivers').is_dir():
                stage = stack.enter_context(TemporaryDirectory(
                    prefix='.dist-previous-html.', dir=root.parent))
                link_pages(root / 'site', Path(stage))
                env['FLUSSDIAGRAMME_PREVIOUS_HTML'] = stage
            print(f'Cleanup: {root}', flush=True)
            for entry in root.iterdir():
                if entry == inner:
                    continue
                if entry.is_symlink() or not entry.is_dir():
                    entry.unlink()
                else:
                    shutil.rmtree(entry)
            inner.unlink()


def run(output, clean, command):
    if not output or not command:
        raise ValueError('Ausgabe und Build-Befehl erforderlich.')
    root = Path(output)
    if root.is_symlink() or root.name in ('', '..'):
        raise ValueError(f'Ungültiges Build-Ziel: {output}')
    # Resolve only the parent, as the Rust supervisor does. Never redirect
    # cleanup to a symlink target or normalize a missing component before "..".
    root = root.parent.resolve(strict=True) / root.name
    if clean and root.exists():
        validate_cleanup(root)
    env = os.environ.copy()
    env.pop('FLUSSDIAGRAMME_PREVIOUS_HTML', None)
    wrapper, *native_paths = build_lock_paths(root)
    with ExitStack() as stack:
        stack.enter_context(lock_files([wrapper], exclusive=True))
        if clean:
            cleanup(root, native_paths, stack, env)
        status = subprocess.run(command, env=env).returncode
        return status if status >= 0 else 128 - status


if __name__ == '__main__':
    try:
        sys.exit(run(sys.argv[1], sys.argv[2] == '1', sys.argv[3:]))
    except (OSError, ValueError) as error:
        print(f'Fehler: {error}', file=sys.stderr)
        sys.exit(2)
