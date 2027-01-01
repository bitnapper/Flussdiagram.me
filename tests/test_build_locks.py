from hashlib import sha256

import pytest

from flussdiagramme.admin_jobs import build_read_lock
from flussdiagramme.admin_rebuild import build_lock
from flussdiagramme.build_locks import build_lock_paths


def test_supervisor_lock_is_shared_and_persistent(tmp_path):
    root = tmp_path / 'output'
    root.mkdir()
    key = sha256(str(root.resolve()).encode()).hexdigest()
    path = tmp_path / 'var' / 'locks' / f'.native-run-{key}.lock'
    with build_lock(root, exclusive=True):
        assert path.is_file()
        with pytest.raises(ValueError, match='gerade verändert'):
            with build_read_lock(root):
                pytest.fail('read lock acquired during exclusive build')
    assert path.is_file()
    with build_read_lock(root):
        assert not list(tmp_path.glob('.native-run-*.lock'))


def test_lock_stays_outside_var_output(tmp_path):
    wrapper, path, _ = build_lock_paths(tmp_path / 'var')
    assert wrapper.parent == path.parent == tmp_path
    assert not (tmp_path / 'var').exists()


def test_lock_directory_rejects_symlink(tmp_path):
    (tmp_path / 'var').symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='Symlink'):
        build_lock_paths(tmp_path / 'output')
