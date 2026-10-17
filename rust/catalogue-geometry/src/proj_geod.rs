//! Owning ABI wrapper for the selected PyProj/PROJ geodesic runtime.
//! C layout/signatures: OSGeo/PROJ src/geodesic.h and src/proj.h.
use libloading::Library;
use serde::{Deserialize, Serialize};
use std::ffi::{c_char, c_int, CStr};
use std::sync::Mutex;
// proj_info returns pointers into shared mutable info/version buffers. Keep
// both the call and pointer reads together; geodesic computations stay unlocked.
static PROJ_INFO_LOCK: Mutex<()> = Mutex::new(());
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
type PolygonArea =
    unsafe extern "C" fn(*const Ellipsoid, *const f64, *const f64, c_int, *mut f64, *mut f64);
#[derive(Deserialize, Serialize)]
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
    polygon_area: PolygonArea,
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
        {
            let _info_guard = PROJ_INFO_LOCK
                .lock()
                .map_err(|_| "PROJ runtime info lock poisoned".to_string())?;
            let version: Version =
                unsafe { *library.get(b"proj_info\0").map_err(|e| e.to_string())? };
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
        }
        let init: Init = unsafe { *library.get(b"geod_init\0").map_err(|e| e.to_string())? };
        let inverse: Inverse =
            unsafe { *library.get(b"geod_inverse\0").map_err(|e| e.to_string())? };
        let polygon_area: PolygonArea = unsafe {
            *library
                .get(b"geod_polygonarea\0")
                .map_err(|e| e.to_string())?
        };
        let mut ellipsoid = Ellipsoid::default();
        unsafe { init(&mut ellipsoid, a, f) };
        Ok(Self {
            ellipsoid,
            inverse,
            polygon_area,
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
    pub fn area(&self, coordinates: &[[f64; 2]]) -> Result<f64, String> {
        if coordinates.iter().flatten().any(|n| !n.is_finite()) {
            return Err("invalid area coordinate".into());
        }
        let lon = coordinates.iter().map(|p| p[0]).collect::<Vec<_>>();
        let lat = coordinates.iter().map(|p| p[1]).collect::<Vec<_>>();
        let (mut area, mut perimeter) = (0., 0.);
        let n = c_int::try_from(coordinates.len()).map_err(|_| "too many polygon coordinates")?;
        unsafe {
            (self.polygon_area)(
                &self.ellipsoid,
                lat.as_ptr(),
                lon.as_ptr(),
                n,
                &mut area,
                &mut perimeter,
            )
        };
        if !area.is_finite() {
            return Err("nonfinite geodesic area".into());
        }
        Ok(area)
    }
}

/// Upgrade raw segment requests using the selected exact runtime. Legacy
/// protocols retain explicitly supplied metrics; modern ones forbid them.
pub(crate) fn prepare_segments(
    value: &mut serde_json::Value,
    modern: u64,
    legacy: u64,
) -> Result<(), String> {
    use serde_json::{json, Value};
    use std::collections::HashMap;
    let request = value.as_object_mut().ok_or("invalid feature request")?;
    let schema = request
        .get("schema_version")
        .and_then(Value::as_u64)
        .ok_or("invalid feature schema")?;
    if schema != modern {
        if request.contains_key("geodesic_runtime") {
            return Err("geodesic runtime requires modern feature schema".into());
        }
        return Ok(());
    }
    let runtime: Runtime = serde_json::from_value(
        request
            .remove("geodesic_runtime")
            .ok_or("missing feature geodesic runtime")?,
    )
    .map_err(|e| e.to_string())?;
    let geod = runtime.open()?;
    let mut coords = HashMap::new();
    for node in request
        .get("nodes")
        .and_then(Value::as_array)
        .ok_or("missing feature nodes")?
    {
        let id = node
            .get("id")
            .and_then(Value::as_i64)
            .ok_or("invalid feature node ID")?;
        let lon = node
            .get("lon")
            .and_then(Value::as_f64)
            .ok_or("invalid feature longitude")?;
        let lat = node
            .get("lat")
            .and_then(Value::as_f64)
            .ok_or("invalid feature latitude")?;
        if !lon.is_finite() || !lat.is_finite() || coords.insert(id, (lon, lat)).is_some() {
            return Err("invalid or duplicate feature node".into());
        }
    }
    for segment in request
        .get_mut("segments")
        .and_then(Value::as_array_mut)
        .ok_or("missing feature segments")?
    {
        let s = segment.as_object_mut().ok_or("invalid feature segment")?;
        if s.contains_key("length_m") {
            return Err("modern feature lengths must be calculated natively".into());
        }
        let nodes = s
            .get("nodes")
            .and_then(Value::as_array)
            .ok_or("missing segment endpoints")?;
        if nodes.len() != 2 {
            return Err("invalid segment endpoint count".into());
        }
        let a = nodes[0]
            .as_i64()
            .and_then(|id| coords.get(&id))
            .ok_or("missing segment node")?;
        let b = nodes[1]
            .as_i64()
            .and_then(|id| coords.get(&id))
            .ok_or("missing segment node")?;
        s.insert("length_m".into(), json!(geod.distance(a.0, a.1, b.0, b.1)?));
    }
    request.insert("schema_version".into(), json!(legacy));
    Ok(())
}
