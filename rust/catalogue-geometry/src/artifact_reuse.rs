//! Optional reuse from the preceding snapshot. A miss must never change that snapshot.
use std::fs::{self, File, Metadata};
use std::io::Read;
use std::path::Path;

// Published artifacts live one or two directories below the output root.
// Reject symlinks in either directory as well as in the artifact itself.
fn matching(previous: &Path, len: u64, mut expected: impl Read) -> Option<Metadata> {
    let parent = previous.parent()?;
    for dir in [parent.parent()?, parent] {
        if !dir.symlink_metadata().ok()?.is_dir() {
            return None;
        }
    }
    let meta = previous.symlink_metadata().ok()?;
    if !meta.is_file() || meta.len() != len {
        return None;
    }
    let mut old = File::open(previous).ok()?;
    let mut left = len;
    let mut a = [0; 16384];
    let mut b = [0; 16384];
    while left > 0 {
        let n = left.min(a.len() as u64) as usize;
        expected.read_exact(&mut a[..n]).ok()?;
        old.read_exact(&mut b[..n]).ok()?;
        if a[..n] != b[..n] {
            return None;
        }
        left -= n as u64;
    }
    (old.read(&mut a[..1]).ok()? == 0).then_some(meta)
}

pub(crate) fn link(previous: &Path, target: &Path, len: u64, expected: impl Read) -> bool {
    matching(previous, len, expected).is_some() && fs::hard_link(previous, target).is_ok()
}

// The publisher still has the exact compressed bytes and an open output file.
pub(crate) fn preserve_stamp_from_bytes(previous: &Path, staged: &File, bytes: &[u8]) {
    if let Some(time) =
        matching(previous, bytes.len() as u64, bytes).and_then(|m| m.modified().ok())
    {
        let _ = staged.set_modified(time);
    }
}

// Recomputed details are already written in a private staging directory.
// Preserve their timestamps before the cache and site share the new inode.
pub(crate) fn preserve_stamp(previous: &Path, staged: &Path) {
    let Ok(file) = File::open(staged) else { return };
    let Ok(meta) = file.metadata() else { return };
    if let Some(time) = matching(previous, meta.len(), &file).and_then(|m| m.modified().ok()) {
        let _ = file.set_modified(time);
    }
}

#[test]
fn reuse_requires_all_bytes_and_never_overwrites_a_target() {
    let dir = tempfile::tempdir().unwrap();
    let previous = dir.path().join("previous");
    let target = dir.path().join("new");
    let mut bytes = vec![1; 32769];
    fs::write(&previous, &bytes).unwrap();
    let len = bytes.len() as u64;
    assert!(!link(&previous, &target, len - 1, bytes.as_slice()));
    assert!(!link(&previous, &target, len, &bytes[..32768]));
    bytes[32768] = 2;
    assert!(!link(&previous, &target, len, bytes.as_slice()));
    assert!(!target.exists());
    bytes[32768] = 1;
    fs::write(&target, b"keep").unwrap();
    assert!(!link(&previous, &target, len, bytes.as_slice()));
    assert_eq!(fs::read(&target).unwrap(), b"keep");
    fs::remove_file(&target).unwrap();
    assert!(link(&previous, &target, len, bytes.as_slice()));
    assert_eq!(fs::read(&target).unwrap(), bytes);
}

#[cfg(unix)]
#[test]
fn reuse_rejects_symlinked_artifacts_and_directories() {
    use std::os::unix::fs::symlink;
    let dir = tempfile::tempdir().unwrap();
    let site = dir.path().join("site");
    let tiles = site.join("tiles");
    fs::create_dir_all(&tiles).unwrap();
    fs::write(tiles.join("tile"), b"abc").unwrap();
    symlink("tile", tiles.join("alias")).unwrap();
    symlink("tiles", site.join("alias")).unwrap();
    symlink("site", dir.path().join("alias")).unwrap();
    for path in ["site/tiles/alias", "site/alias/tile", "alias/tiles/tile"] {
        assert!(!link(
            &dir.path().join(path),
            &dir.path().join("new"),
            3,
            &b"abc"[..]
        ));
    }
}
