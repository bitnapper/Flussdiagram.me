//! Owning ABI wrapper for the selected PyProj/PROJ geodesic runtime.
//! C layout/signatures: OSGeo/PROJ src/geodesic.h and src/proj.h.
use libloading::Library;
use serde::Deserialize;
use std::ffi::{c_char, c_int, CStr};
#[repr(C)]
#[derive(Default)]
struct Ellipsoid {
    a: f64,
    f: f64,
    f1: f64,
    e2: f64,
    ep2: f64,
    n: f64,
    b: f64,
    c2: f64,
    etol2: f64,
    a3x: [f64; 6],
    c3x: [f64; 15],
    c4x: [f64; 21],
}
#[repr(C)]
struct Info {
    major: c_int,
    minor: c_int,
    patch: c_int,
    release: *const c_char,
    version: *const c_char,
    searchpath: *const c_char,
    paths: *const *const c_char,
    path_count: usize,
}
type Init = unsafe extern "C" fn(*mut Ellipsoid, f64, f64);
type Inverse =
    unsafe extern "C" fn(*const Ellipsoid, f64, f64, f64, f64, *mut f64, *mut f64, *mut f64);
type Version = unsafe extern "C" fn() -> Info;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Runtime {
    pub library: String,
    pub version: String,
    pub a: f64,
    pub f: f64,
}
impl Runtime {
    pub(crate) fn open(&self) -> Result<Geod, String> {
        Geod::load(&self.library, &self.version, self.a, self.f)
    }
}

pub struct Geod {
    ellipsoid: Ellipsoid,
    inverse: Inverse,
    _library: Library,
    _dependencies: Vec<Library>,
}
impl Geod {
    pub fn load(path: &str, expected: &str, a: f64, f: f64) -> Result<Self, String> {
        if !a.is_finite() || a <= 0.0 || !f.is_finite() {
            return Err("invalid geodesic ellipsoid".into());
        }
        let mut dependencies = vec![];
        // Ordinary bundled/system RPATH is preferred. If unavailable, preload
        // only selected runtime siblings in dependency order, retaining handles.
        let library = match unsafe { Library::new(path) } {
            Ok(library) => library,
            Err(first) => {
                let parent = std::path::Path::new(path)
                    .parent()
                    .ok_or_else(|| first.to_string())?;
                let entries: Vec<_> = std::fs::read_dir(parent)
                    .map_err(|e| e.to_string())?
                    .filter_map(Result::ok)
                    .map(|e| e.path())
                    .collect();
                for prefix in ["libnghttp2-", "libsqlite3-", "libcurl-", "libtiff-"] {
                    let files: Vec<_> = entries
                        .iter()
                        .filter(|p| {
                            p.is_file()
                                && p.file_name().and_then(|s| s.to_str()).is_some_and(|s| {
                                    s.starts_with(prefix)
                                        && (s.contains(".so") || s.ends_with(".dylib"))
                                })
                        })
                        .collect();
                    if files.len() > 1 {
                        return Err("ambiguous bundled PROJ dependency".into());
                    }
                    if let Some(file) = files.first() {
                        dependencies
                            .push(unsafe { Library::new(file) }.map_err(|e| e.to_string())?);
                    }
                }
                unsafe { Library::new(path) }
                    .map_err(|e| format!("PROJ geodesic load failed: {first}; {e}"))?
            }
        };
        // SAFETY: signatures and layouts match the public C ABI. Function
        // pointers and dependency handles outlive all calls; storage is owned.
        let version: Version = unsafe { *library.get(b"proj_info\0").map_err(|e| e.to_string())? };
        let info = unsafe { version() };
        if info.version.is_null()
            || unsafe { CStr::from_ptr(info.version) }
                .to_str()
                .map_err(|e| e.to_string())?
                != expected
        {
            return Err("PROJ runtime version mismatch".into());
        }
        if info.major != 9 {
            return Err("PROJ geodesic ABI requires PROJ 9".into());
        }
        let init: Init = unsafe { *library.get(b"geod_init\0").map_err(|e| e.to_string())? };
        let inverse: Inverse =
            unsafe { *library.get(b"geod_inverse\0").map_err(|e| e.to_string())? };
        let mut ellipsoid = Ellipsoid::default();
        unsafe { init(&mut ellipsoid, a, f) };
        Ok(Self {
            ellipsoid,
            inverse,
            _library: library,
            _dependencies: dependencies,
        })
    }
    pub fn distance(&self, lon1: f64, lat1: f64, lon2: f64, lat2: f64) -> Result<f64, String> {
        if !lon1.is_finite() || !lon2.is_finite() || !lat1.is_finite() || !lat2.is_finite() {
            return Err("nonfinite coordinates".into());
        }
        let mut distance = 0.;
        unsafe {
            (self.inverse)(
                &self.ellipsoid,
                lat1,
                lon1,
                lat2,
                lon2,
                &mut distance,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
            )
        };
        if !distance.is_finite() {
            return Err("invalid geodesic coordinates".into());
        }
        Ok(distance.abs())
    }
}
