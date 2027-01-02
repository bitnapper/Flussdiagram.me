//! Compact native filenames shared by output verification and publication.
use std::{ffi::OsStr, fs, path::Path};

// On 64-bit Unix the length, tag and 22 bytes fit in the space of one
// OsString. Keep short names in the sortable array without a heap allocation
// per retained name. Compare native strings, never enum tags or lossy text.
pub(super) enum Name {
    #[cfg(unix)]
    Inline {
        len: u8,
        bytes: [u8; 22],
    },
    Owned(Box<std::ffi::OsStr>),
}

impl From<std::ffi::OsString> for Name {
    fn from(name: std::ffi::OsString) -> Self {
        #[cfg(unix)]
        {
            use std::os::unix::ffi::OsStrExt;
            let mut bytes = [0; 22];
            if name.len() <= bytes.len() {
                bytes[..name.len()].copy_from_slice(name.as_bytes());
                return Self::Inline {
                    len: name.len() as u8,
                    bytes,
                };
            }
        }
        Self::Owned(name.into_boxed_os_str())
    }
}

impl Name {
    pub(super) fn as_os_str(&self) -> &std::ffi::OsStr {
        match self {
            #[cfg(unix)]
            Self::Inline { len, bytes } => {
                use std::os::unix::ffi::OsStrExt;
                std::ffi::OsStr::from_bytes(&bytes[..usize::from(*len)])
            }
            Self::Owned(name) => name,
        }
    }
}

// Keep only the name and file type. Read the type from DirEntry before
// dropping it so filesystems with d_type need no additional metadata lookup.
pub(super) fn entries(
    dir: &Path,
    skip: impl Fn(&OsStr) -> bool,
) -> Result<Vec<(Name, fs::FileType)>, String> {
    let mut entries = Vec::new();
    for entry in fs::read_dir(dir).map_err(|e| e.to_string())? {
        let entry = entry.map_err(|e| e.to_string())?;
        let name = entry.file_name();
        if !skip(&name) {
            let kind = entry.file_type().map_err(|e| e.to_string())?;
            entries.push((Name::from(name), kind));
        }
    }
    entries.sort_unstable_by(|(a, _), (b, _)| a.as_os_str().cmp(b.as_os_str()));
    Ok(entries)
}
