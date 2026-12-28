//! Small owning wrapper around the reentrant GEOS C API.
//!
//! All symbols retain their Library; geometries borrow their context and destroy
//! themselves before it can finish. Contexts are neither Send nor Sync. Geometry
//! input uses exact f64 WKB, avoiding C constructor ownership transfers.
use libloading::Library;
use serde_json::{json, Value};
use std::cell::RefCell;
use std::ffi::{c_char, c_int, c_uint, c_void, CStr};
use std::marker::PhantomData;
use std::rc::Rc;

type Handle = *mut c_void;
type Raw = *mut c_void;
type Init = unsafe extern "C" fn() -> Handle;
type Finish = unsafe extern "C" fn(Handle);
type Version = unsafe extern "C" fn() -> *const c_char;
type Handler = Option<unsafe extern "C" fn(*const c_char, *mut c_void)>;
type SetHandler = unsafe extern "C" fn(Handle, Handler, *mut c_void) -> Handler;
type CreateReader = unsafe extern "C" fn(Handle) -> Raw;
type Destroy = unsafe extern "C" fn(Handle, Raw);
type Read = unsafe extern "C" fn(Handle, Raw, *const u8, usize) -> Raw;
type Unary = unsafe extern "C" fn(Handle, *const c_void) -> Raw;
type Binary = unsafe extern "C" fn(Handle, *const c_void, *const c_void) -> Raw;
type Predicate = unsafe extern "C" fn(Handle, *const c_void) -> c_char;
type BinaryPredicate = unsafe extern "C" fn(Handle, *const c_void, *const c_void) -> c_char;
type Number = unsafe extern "C" fn(Handle, *const c_void, *mut f64) -> c_int;
type Integer = unsafe extern "C" fn(Handle, *const c_void) -> c_int;
type Part = unsafe extern "C" fn(Handle, *const c_void, c_int) -> *const c_void;
type Polygonize = unsafe extern "C" fn(Handle, *const *const c_void, c_uint) -> Raw;
type Project = unsafe extern "C" fn(Handle, *const c_void, *const c_void) -> f64;
type Coordinates = unsafe extern "C" fn(Handle, *const c_void) -> *const c_void;
type CoordSize = unsafe extern "C" fn(Handle, *const c_void, *mut c_uint) -> c_int;
type CoordValue = unsafe extern "C" fn(Handle, *const c_void, c_uint, *mut f64) -> c_int;
type Interpolate = unsafe extern "C" fn(Handle, *const c_void, f64) -> Raw;
type Orient = unsafe extern "C" fn(Handle, Raw, c_int) -> c_int;
type TreeCreate = unsafe extern "C" fn(Handle, usize) -> Raw;
type TreeInsert = unsafe extern "C" fn(Handle, Raw, *const c_void, *mut c_void);
type QueryCallback = unsafe extern "C" fn(*mut c_void, *mut c_void);
type TreeQuery = unsafe extern "C" fn(Handle, Raw, *const c_void, QueryCallback, *mut c_void);

struct Api {
    init: Init,
    finish: Finish,
    version: Version,
    set_error: SetHandler,
    reader_create: CreateReader,
    reader_destroy: Destroy,
    read: Read,
    to_wkb: unsafe extern "C" fn(Handle, *const c_void, *mut usize) -> *mut u8,
    free: Destroy,
    destroy: Destroy,
    clone: Unary,
    union: Unary,
    make_valid: Unary,
    boundary: Unary,
    intersection: Binary,
    difference: Binary,
    empty: Predicate,
    valid: Predicate,
    covers: BinaryPredicate,
    contains: BinaryPredicate,
    length: Number,
    xmin: Number,
    ymin: Number,
    xmax: Number,
    ymax: Number,
    kind: Integer,
    count: Integer,
    part: Part,
    polygonize: Polygonize,
    project: Project,
    coordinates: Coordinates,
    coord_size: CoordSize,
    coord_x: CoordValue,
    coord_y: CoordValue,
    exterior: Unary,
    interior: Part,
    interior_count: Integer,
    centroid: Unary,
    interpolate: Interpolate,
    nearest: Binary,
    coord_destroy: Destroy,
    orient: Option<Orient>,
    tree_create: TreeCreate,
    tree_insert: TreeInsert,
    tree_query: TreeQuery,
    tree_destroy: Destroy,
    _library: Library,
    _dependencies: Vec<Library>,
}
impl Api {
    fn load(path: &str) -> Result<Self, String> {
        // Some bundled wheels have no usable $ORIGIN search path in libgeos_c.
        // Load their uniquely named sibling first; its SONAME satisfies DT_NEEDED.
        // Retain it until after the C library is unloaded. Never probe other dirs.
        let mut dependencies = Vec::new();
        if let Some(parent) = std::path::Path::new(path)
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
        {
            if let Ok(entries) = std::fs::read_dir(parent) {
                let cores: Vec<_> = entries
                    .filter_map(Result::ok)
                    .map(|e| e.path())
                    .filter(|p| {
                        p.is_file()
                            && p.file_name().and_then(|s| s.to_str()).is_some_and(|s| {
                                s.starts_with("libgeos-")
                                    && (s.contains(".so") || s.ends_with(".dylib"))
                            })
                    })
                    .collect();
                if cores.len() > 1 {
                    return Err("ambiguous bundled GEOS core runtime".into());
                }
                if let Some(core) = cores.first() {
                    // SAFETY: this is the selected runtime's bundled dependency;
                    // its handle remains alive beyond all C API calls and dlclose.
                    dependencies.push(
                        unsafe { Library::new(core) }
                            .map_err(|e| format!("GEOS core load failed: {e}"))?,
                    );
                }
            }
        }
        // SAFETY: the proof adapter selects the GEOS C runtime. Signatures below
        // match geos_c.h; copied function pointers remain backed by _library.
        let library =
            unsafe { Library::new(path) }.map_err(|e| format!("GEOS load failed: {e}"))?;
        macro_rules! symbol {
            ($name:literal) => {
                unsafe {
                    *library
                        .get(concat!($name, "\0").as_bytes())
                        .map_err(|e| format!("GEOS symbol {}: {e}", $name))?
                }
            };
        }
        Ok(Self {
            init: symbol!("GEOS_init_r"),
            finish: symbol!("GEOS_finish_r"),
            version: symbol!("GEOSversion"),
            set_error: symbol!("GEOSContext_setErrorMessageHandler_r"),
            reader_create: symbol!("GEOSWKBReader_create_r"),
            reader_destroy: symbol!("GEOSWKBReader_destroy_r"),
            to_wkb: symbol!("GEOSGeomToWKB_buf_r"),
            free: symbol!("GEOSFree_r"),
            read: symbol!("GEOSWKBReader_read_r"),
            destroy: symbol!("GEOSGeom_destroy_r"),
            clone: symbol!("GEOSGeom_clone_r"),
            union: symbol!("GEOSUnaryUnion_r"),
            make_valid: symbol!("GEOSMakeValid_r"),
            boundary: symbol!("GEOSBoundary_r"),
            intersection: symbol!("GEOSIntersection_r"),
            difference: symbol!("GEOSDifference_r"),
            empty: symbol!("GEOSisEmpty_r"),
            valid: symbol!("GEOSisValid_r"),
            covers: symbol!("GEOSCovers_r"),
            contains: symbol!("GEOSContains_r"),
            length: symbol!("GEOSLength_r"),
            xmin: symbol!("GEOSGeom_getXMin_r"),
            ymin: symbol!("GEOSGeom_getYMin_r"),
            xmax: symbol!("GEOSGeom_getXMax_r"),
            ymax: symbol!("GEOSGeom_getYMax_r"),
            kind: symbol!("GEOSGeomTypeId_r"),
            count: symbol!("GEOSGetNumGeometries_r"),
            part: symbol!("GEOSGetGeometryN_r"),
            polygonize: symbol!("GEOSPolygonize_r"),
            project: symbol!("GEOSProject_r"),
            coordinates: symbol!("GEOSGeom_getCoordSeq_r"),
            coord_size: symbol!("GEOSCoordSeq_getSize_r"),
            coord_x: symbol!("GEOSCoordSeq_getX_r"),
            coord_y: symbol!("GEOSCoordSeq_getY_r"),
            exterior: symbol!("GEOSGetExteriorRing_r"),
            interior: symbol!("GEOSGetInteriorRingN_r"),
            interior_count: symbol!("GEOSGetNumInteriorRings_r"),
            centroid: symbol!("GEOSGetCentroid_r"),
            interpolate: symbol!("GEOSInterpolate_r"),
            nearest: symbol!("GEOSNearestPoints_r"),
            coord_destroy: symbol!("GEOSCoordSeq_destroy_r"),
            orient: unsafe {
                library
                    .get::<Orient>(b"GEOSOrientPolygons_r\0")
                    .ok()
                    .map(|symbol| *symbol)
            },
            tree_create: symbol!("GEOSSTRtree_create_r"),
            tree_insert: symbol!("GEOSSTRtree_insert_r"),
            tree_query: symbol!("GEOSSTRtree_query_r"),
            tree_destroy: symbol!("GEOSSTRtree_destroy_r"),
            _library: library,
            _dependencies: dependencies,
        })
    }
}
unsafe extern "C" fn record_error(message: *const c_char, data: *mut c_void) {
    if message.is_null() || data.is_null() {
        return;
    }
    // SAFETY: GEOS supplies a NUL-terminated message. data points to the stable
    // boxed slot retained by Context until after GEOS_finish_r.
    let slot = unsafe { &*(data as *const RefCell<String>) };
    if let Ok(mut slot) = slot.try_borrow_mut() {
        *slot = unsafe { CStr::from_ptr(message) }
            .to_string_lossy()
            .into_owned();
    }
}
pub struct Context {
    api: Api,
    handle: Handle,
    reader: Raw,
    errors: Box<RefCell<String>>,
    _single_thread: PhantomData<Rc<()>>,
}
pub struct Geometry<'a> {
    context: &'a Context,
    ptr: Raw,
}
pub struct SpatialIndex<'a> {
    context: &'a Context,
    ptr: Raw,
    items: Vec<usize>,
    _geometries: &'a [Geometry<'a>],
}
impl Drop for SpatialIndex<'_> {
    fn drop(&mut self) {
        unsafe { (self.context.api.tree_destroy)(self.context.handle, self.ptr) };
    }
}
unsafe extern "C" fn query_item(item: *mut c_void, data: *mut c_void) {
    if !item.is_null() && !data.is_null() {
        unsafe {
            (&mut *(data as *mut Vec<usize>)).push(*(item as *const usize));
        }
    }
}
impl SpatialIndex<'_> {
    pub fn query(&self, target: &Geometry<'_>) -> Result<Vec<usize>, String> {
        if !std::ptr::eq(self.context, target.context) {
            return Err("GEOS context mismatch".into());
        }
        let mut out = Vec::<usize>::new();
        self.context.errors.borrow_mut().clear();
        unsafe {
            (self.context.api.tree_query)(
                self.context.handle,
                self.ptr,
                target.ptr,
                query_item,
                (&mut out as *mut Vec<usize>).cast(),
            )
        };
        if !self.context.errors.borrow().is_empty() {
            return Err(self.context.error("spatial query"));
        }
        Ok(out)
    }
}
impl Drop for Geometry<'_> {
    fn drop(&mut self) {
        // SAFETY: this owning geometry is destroyed exactly once in its live context.
        unsafe { (self.context.api.destroy)(self.context.handle, self.ptr) };
    }
}
impl Drop for Context {
    fn drop(&mut self) {
        // SAFETY: all borrowing geometries have already dropped. The library and
        // callback storage remain alive through both cleanup calls.
        unsafe {
            if !self.reader.is_null() {
                (self.api.reader_destroy)(self.handle, self.reader);
            }
            (self.api.finish)(self.handle);
        }
    }
}
impl Context {
    pub fn new(path: &str, expected_version: &str) -> Result<Self, String> {
        let api = Api::load(path)?;
        // SAFETY: GEOSversion returns static library-owned text.
        let version = unsafe { (api.version)() };
        if version.is_null()
            || unsafe { CStr::from_ptr(version) }.to_bytes() != expected_version.as_bytes()
        {
            return Err("GEOS runtime version differs from Python reference".into());
        }
        let handle = unsafe { (api.init)() };
        if handle.is_null() {
            return Err("GEOS context initialization failed".into());
        }
        let mut context = Self {
            api,
            handle,
            reader: std::ptr::null_mut(),
            errors: Box::new(RefCell::new(String::new())),
            _single_thread: PhantomData,
        };
        unsafe {
            (context.api.set_error)(
                handle,
                Some(record_error),
                (&*context.errors as *const RefCell<String>)
                    .cast_mut()
                    .cast(),
            );
            context.reader = (context.api.reader_create)(handle);
        }
        if context.reader.is_null() {
            return Err(context.error("reader initialization"));
        }
        Ok(context)
    }
    fn error(&self, operation: &str) -> String {
        format!("GEOS {operation} failed: {}", self.errors.borrow())
    }
    fn owned(&self, ptr: Raw, operation: &str) -> Result<Geometry<'_>, String> {
        if ptr.is_null() {
            Err(self.error(operation))
        } else {
            Ok(Geometry { context: self, ptr })
        }
    }
    pub(crate) fn read(&self, bytes: &[u8]) -> Result<Geometry<'_>, String> {
        // SAFETY: the reader/context and complete WKB buffer remain live.
        self.owned(
            unsafe { (self.api.read)(self.handle, self.reader, bytes.as_ptr(), bytes.len()) },
            "WKB read",
        )
    }
    pub fn point(&self, coordinate: [f64; 2]) -> Result<Geometry<'_>, String> {
        let mut bytes = header(1);
        coords(&mut bytes, &[coordinate])?;
        self.read(&bytes)
    }
    pub fn line(&self, coordinates: &[[f64; 2]]) -> Result<Geometry<'_>, String> {
        if coordinates.len() < 2 {
            return Err("GEOS line requires at least two coordinates".into());
        }
        let mut bytes = header(2);
        count(&mut bytes, coordinates.len())?;
        coords(&mut bytes, coordinates)?;
        self.read(&bytes)
    }
    pub fn polygon(&self, coordinates: &[[f64; 2]]) -> Result<Geometry<'_>, String> {
        if coordinates.len() < 4 || coordinates.first() != coordinates.last() {
            return Err("GEOS polygon requires a closed coordinate ring".into());
        }
        let mut bytes = header(3);
        count(&mut bytes, 1)?;
        count(&mut bytes, coordinates.len())?;
        coords(&mut bytes, coordinates)?;
        self.read(&bytes)
    }
    pub fn polygonize(&self, lines: &[Geometry<'_>]) -> Result<Geometry<'_>, String> {
        if lines.iter().any(|g| !std::ptr::eq(g.context, self)) {
            return Err("GEOS context mismatch".into());
        }
        let pointers: Vec<_> = lines.iter().map(|g| g.ptr.cast_const()).collect();
        let n = u32::try_from(pointers.len()).map_err(|_| "too many GEOS lines")?;
        // SAFETY: polygonize borrows its input array and geometries; output is owned.
        self.owned(
            unsafe { (self.api.polygonize)(self.handle, pointers.as_ptr(), n) },
            "polygonize",
        )
    }
    pub fn read_geojson(&self, value: &Value) -> Result<Geometry<'_>, String> {
        self.read(&geojson_wkb(value)?)
    }
    pub fn collection(&self, kind: u32, parts: &[Geometry<'_>]) -> Result<Geometry<'_>, String> {
        if parts.iter().any(|g| !std::ptr::eq(g.context, self)) {
            return Err("GEOS context mismatch".into());
        }
        let mut bytes = header(kind);
        count(&mut bytes, parts.len())?;
        for part in parts {
            bytes.extend(geojson_wkb(&part.geojson()?)?);
        }
        self.read(&bytes)
    }
    pub fn error_detail(&self) -> String {
        self.errors.borrow().clone()
    }
    pub fn spatial_index<'a>(
        &'a self,
        geometries: &'a [Geometry<'a>],
    ) -> Result<SpatialIndex<'a>, String> {
        let ptr = unsafe { (self.api.tree_create)(self.handle, 10) };
        if ptr.is_null() {
            return Err(self.error("spatial index"));
        }
        let mut index = SpatialIndex {
            context: self,
            ptr,
            items: (0..geometries.len()).collect(),
            _geometries: geometries,
        };
        for (i, g) in geometries.iter().enumerate() {
            if !std::ptr::eq(g.context, self) {
                return Err("GEOS context mismatch".into());
            }
            if !g.empty()? {
                unsafe {
                    (self.api.tree_insert)(
                        self.handle,
                        ptr,
                        g.ptr,
                        (&mut index.items[i] as *mut usize).cast(),
                    )
                };
            }
        }
        Ok(index)
    }
}
fn geojson_wkb(value: &Value) -> Result<Vec<u8>, String> {
    let kind = value["type"].as_str().ok_or("missing GeoJSON type")?;
    let coordinates = &value["coordinates"];
    fn pair(value: &Value) -> Result<[f64; 2], String> {
        let a = value
            .as_array()
            .filter(|a| a.len() == 2)
            .ok_or("GeoJSON requires 2D coordinates")?;
        Ok([
            a[0].as_f64()
                .filter(|n| n.is_finite())
                .ok_or("invalid coordinate")?,
            a[1].as_f64()
                .filter(|n| n.is_finite())
                .ok_or("invalid coordinate")?,
        ])
    }
    fn line(value: &Value) -> Result<Vec<[f64; 2]>, String> {
        value
            .as_array()
            .ok_or("invalid coordinate array")?
            .iter()
            .map(pair)
            .collect()
    }
    let mut bytes = header(match kind {
        "Point" => 1,
        "LineString" => 2,
        "Polygon" => 3,
        "MultiPoint" => 4,
        "MultiLineString" => 5,
        "MultiPolygon" => 6,
        "GeometryCollection" => 7,
        _ => return Err("unsupported GeoJSON geometry".into()),
    });
    match kind {
        "Point" => coords(&mut bytes, &[pair(coordinates)?])?,
        "LineString" => {
            let c = line(coordinates)?;
            count(&mut bytes, c.len())?;
            coords(&mut bytes, &c)?;
        }
        "Polygon" => {
            let rings = coordinates.as_array().ok_or("invalid polygon rings")?;
            count(&mut bytes, rings.len())?;
            for ring in rings {
                let c = line(ring)?;
                count(&mut bytes, c.len())?;
                coords(&mut bytes, &c)?;
            }
        }
        "GeometryCollection" => {
            let parts = value["geometries"]
                .as_array()
                .ok_or("invalid geometry collection")?;
            count(&mut bytes, parts.len())?;
            for part in parts {
                bytes.extend(geojson_wkb(part)?);
            }
        }
        _ => {
            let parts = coordinates
                .as_array()
                .ok_or("invalid multipart coordinates")?;
            count(&mut bytes, parts.len())?;
            let single = match kind {
                "MultiPoint" => "Point",
                "MultiLineString" => "LineString",
                _ => "Polygon",
            };
            for part in parts {
                bytes.extend(geojson_wkb(&json!({"type":single,"coordinates":part}))?);
            }
        }
    }
    Ok(bytes)
}
fn header(kind: u32) -> Vec<u8> {
    let mut bytes = vec![1];
    bytes.extend(kind.to_le_bytes());
    bytes
}
fn count(bytes: &mut Vec<u8>, value: usize) -> Result<(), String> {
    bytes.extend(
        u32::try_from(value)
            .map_err(|_| "too many WKB coordinates")?
            .to_le_bytes(),
    );
    Ok(())
}
fn coords(bytes: &mut Vec<u8>, coordinates: &[[f64; 2]]) -> Result<(), String> {
    for value in coordinates.iter().flatten() {
        if !value.is_finite() {
            return Err("non-finite GEOS coordinate".into());
        }
        bytes.extend(value.to_le_bytes());
    }
    Ok(())
}
impl<'a> Geometry<'a> {
    pub fn kind(&self) -> Result<i32, String> {
        let kind = unsafe { (self.context.api.kind)(self.context.handle, self.ptr) };
        if kind < 0 {
            Err(self.context.error("geometry type"))
        } else {
            Ok(kind)
        }
    }
    pub fn clone_owned(&self) -> Result<Geometry<'a>, String> {
        self.unary(self.context.api.clone, "clone")
    }
    pub fn parts(&self) -> Result<Vec<Geometry<'a>>, String> {
        if self.kind()? < 4 {
            return Ok(vec![]);
        }
        (0..self.count()?)
            .map(|i| {
                let ptr =
                    unsafe { (self.context.api.part)(self.context.handle, self.ptr, i as c_int) };
                if ptr.is_null() {
                    return Err(self.context.error("geometry part"));
                }
                self.context.owned(
                    unsafe { (self.context.api.clone)(self.context.handle, ptr) },
                    "part clone",
                )
            })
            .collect()
    }
    fn sequence(&self, seq: *const c_void) -> Result<Vec<[f64; 2]>, String> {
        if seq.is_null() {
            return Err(self.context.error("coordinate sequence"));
        }
        let mut size = 0;
        if unsafe { (self.context.api.coord_size)(self.context.handle, seq, &mut size) } != 1 {
            return Err(self.context.error("coordinate size"));
        }
        let mut values = Vec::new();
        for i in 0..size {
            let mut p = [0.; 2];
            for (axis, f) in [self.context.api.coord_x, self.context.api.coord_y]
                .into_iter()
                .enumerate()
            {
                if unsafe { f(self.context.handle, seq, i, &mut p[axis]) } != 1
                    || !p[axis].is_finite()
                {
                    return Err(self.context.error("coordinate value"));
                }
            }
            values.push(p);
        }
        Ok(values)
    }
    pub fn coordinates(&self) -> Result<Vec<[f64; 2]>, String> {
        self.sequence(unsafe { (self.context.api.coordinates)(self.context.handle, self.ptr) })
    }
    pub fn polygon_rings(&self) -> Result<Vec<Vec<[f64; 2]>>, String> {
        if self.empty()? {
            return Ok(vec![]);
        }
        if self.kind()? != 3 {
            return Err("expected polygon".into());
        }
        let exterior = unsafe { (self.context.api.exterior)(self.context.handle, self.ptr) };
        if exterior.is_null() {
            return Err(self.context.error("exterior ring"));
        }
        let mut rings = vec![self
            .sequence(unsafe { (self.context.api.coordinates)(self.context.handle, exterior) })?];
        let size = unsafe { (self.context.api.interior_count)(self.context.handle, self.ptr) };
        if size < 0 {
            return Err(self.context.error("interior rings"));
        }
        for i in 0..size {
            let ptr = unsafe { (self.context.api.interior)(self.context.handle, self.ptr, i) };
            if ptr.is_null() {
                return Err(self.context.error("interior ring"));
            }
            rings.push(
                self.sequence(unsafe { (self.context.api.coordinates)(self.context.handle, ptr) })?,
            );
        }
        Ok(rings)
    }
    pub fn geojson(&self) -> Result<Value, String> {
        Ok(match self.kind()? {
            0 => {
                json!({"type":"Point","coordinates":self.coordinates()?.first().ok_or("empty point mapping")?})
            }
            1 | 2 => json!({"type":"LineString","coordinates":self.coordinates()?}),
            3 => json!({"type":"Polygon","coordinates":self.polygon_rings()?}),
            kind @ 4..=6 => {
                let coordinates = self
                    .parts()?
                    .iter()
                    .map(|g| Ok(g.geojson()?["coordinates"].clone()))
                    .collect::<Result<Vec<Value>, String>>()?;
                json!({"type":match kind {4=>"MultiPoint",5=>"MultiLineString",_=>"MultiPolygon"},"coordinates":coordinates})
            }
            7 => {
                json!({"type":"GeometryCollection","geometries":self.parts()?.iter().map(Self::geojson).collect::<Result<Vec<_>,_>>()?})
            }
            _ => return Err("unsupported geometry mapping".into()),
        })
    }
    pub fn centroid(&self) -> Result<Geometry<'a>, String> {
        self.unary(self.context.api.centroid, "centroid")
    }
    pub fn oriented(&self) -> Result<Geometry<'a>, String> {
        let copy = self.clone_owned()?;
        let orient = self
            .context
            .api
            .orient
            .ok_or("native polygon area requires GEOS 3.12 or newer")?;
        if unsafe { orient(self.context.handle, copy.ptr, 0) } != 0 {
            return Err(self.context.error("polygon orientation"));
        }
        Ok(copy)
    }
    pub fn interpolate(&self, distance: f64) -> Result<Geometry<'a>, String> {
        if !distance.is_finite() {
            return Err("invalid interpolation distance".into());
        }
        self.context.owned(
            unsafe { (self.context.api.interpolate)(self.context.handle, self.ptr, distance) },
            "interpolate",
        )
    }
    pub fn nearest(&self, other: &Geometry<'_>) -> Result<[f64; 2], String> {
        if !std::ptr::eq(self.context, other.context) {
            return Err("GEOS context mismatch".into());
        }
        let seq = unsafe { (self.context.api.nearest)(self.context.handle, self.ptr, other.ptr) };
        if seq.is_null() {
            return Err(self.context.error("nearest points"));
        }
        let result = self
            .sequence(seq)
            .and_then(|v| v.first().copied().ok_or("empty nearest points".into()));
        unsafe { (self.context.api.coord_destroy)(self.context.handle, seq) };
        result
    }
    fn unary(&self, function: Unary, name: &str) -> Result<Geometry<'a>, String> {
        self.context
            .owned(unsafe { function(self.context.handle, self.ptr) }, name)
    }
    fn binary(
        &self,
        other: &Geometry<'_>,
        function: Binary,
        name: &str,
    ) -> Result<Geometry<'a>, String> {
        if !std::ptr::eq(self.context, other.context) {
            return Err("GEOS context mismatch".into());
        }
        self.context.owned(
            unsafe { function(self.context.handle, self.ptr, other.ptr) },
            name,
        )
    }
    pub fn union(&self) -> Result<Geometry<'a>, String> {
        self.unary(self.context.api.union, "unary union")
    }
    pub fn make_valid(&self) -> Result<Geometry<'a>, String> {
        self.unary(self.context.api.make_valid, "make valid")
    }
    pub fn boundary(&self) -> Result<Geometry<'a>, String> {
        self.unary(self.context.api.boundary, "boundary")
    }
    pub fn intersection(&self, other: &Geometry<'_>) -> Result<Geometry<'a>, String> {
        self.binary(other, self.context.api.intersection, "intersection")
    }
    pub fn difference(&self, other: &Geometry<'_>) -> Result<Geometry<'a>, String> {
        self.binary(other, self.context.api.difference, "difference")
    }
    fn predicate(&self, function: Predicate, name: &str) -> Result<bool, String> {
        predicate(
            unsafe { function(self.context.handle, self.ptr) },
            self.context,
            name,
        )
    }
    pub fn empty(&self) -> Result<bool, String> {
        self.predicate(self.context.api.empty, "isEmpty")
    }
    pub fn valid(&self) -> Result<bool, String> {
        self.predicate(self.context.api.valid, "isValid")
    }
    pub fn covers(&self, other: &Geometry<'_>) -> Result<bool, String> {
        if !std::ptr::eq(self.context, other.context) {
            return Err("GEOS context mismatch".into());
        }
        predicate(
            unsafe { (self.context.api.covers)(self.context.handle, self.ptr, other.ptr) },
            self.context,
            "covers",
        )
    }
    pub fn contains(&self, other: &Geometry<'_>) -> Result<bool, String> {
        if !std::ptr::eq(self.context, other.context) {
            return Err("GEOS context mismatch".into());
        }
        predicate(
            unsafe { (self.context.api.contains)(self.context.handle, self.ptr, other.ptr) },
            self.context,
            "contains",
        )
    }
    fn number(&self, function: Number, name: &str) -> Result<f64, String> {
        let mut result = 0.;
        if unsafe { function(self.context.handle, self.ptr, &mut result) } != 1
            || !result.is_finite()
        {
            return Err(self.context.error(name));
        }
        Ok(result)
    }
    pub fn length(&self) -> Result<f64, String> {
        self.number(self.context.api.length, "length")
    }
    pub(crate) fn write_wkb(&self, out: &mut impl std::io::Write) -> Result<usize, String> {
        let c = self.context;
        let mut len = 0;
        // SAFETY: GEOS returns an owned buffer of len bytes. Release it with
        // the originating context even when writing the temporary file fails.
        unsafe {
            let ptr = (c.api.to_wkb)(c.handle, self.ptr, &mut len);
            if ptr.is_null() {
                return Err(c.error("WKB export"));
            }
            let result = out.write_all(std::slice::from_raw_parts(ptr, len));
            (c.api.free)(c.handle, ptr.cast());
            result.map_err(|e| e.to_string())?;
        }
        Ok(len)
    }
    pub fn bounds(&self) -> Result<[f64; 4], String> {
        Ok([
            self.number(self.context.api.xmin, "xmin")?,
            self.number(self.context.api.ymin, "ymin")?,
            self.number(self.context.api.xmax, "xmax")?,
            self.number(self.context.api.ymax, "ymax")?,
        ])
    }
    pub fn project(&self, point: &Geometry<'_>) -> Result<f64, String> {
        if !std::ptr::eq(self.context, point.context) {
            return Err("GEOS context mismatch".into());
        }
        let value = unsafe { (self.context.api.project)(self.context.handle, self.ptr, point.ptr) };
        if !value.is_finite() || value < 0. {
            return Err(self.context.error("project"));
        }
        Ok(value)
    }
    pub fn count(&self) -> Result<usize, String> {
        usize::try_from(unsafe { (self.context.api.count)(self.context.handle, self.ptr) })
            .map_err(|_| self.context.error("geometry count"))
    }
    pub fn line_parts(&self) -> Result<Vec<Geometry<'a>>, String> {
        let kind = unsafe { (self.context.api.kind)(self.context.handle, self.ptr) };
        if kind < 0 {
            return Err(self.context.error("geometry type"));
        }
        if kind == 1 {
            return Ok(vec![self.unary(self.context.api.clone, "clone")?]);
        }
        if !(4..=7).contains(&kind) {
            return Ok(vec![]);
        }
        let mut parts = Vec::new();
        for i in 0..self.count()? {
            let ptr = unsafe { (self.context.api.part)(self.context.handle, self.ptr, i as c_int) };
            if ptr.is_null() {
                return Err(self.context.error("geometry part"));
            }
            if unsafe { (self.context.api.kind)(self.context.handle, ptr) } == 1 {
                parts.push(self.context.owned(
                    unsafe { (self.context.api.clone)(self.context.handle, ptr) },
                    "part clone",
                )?);
            }
        }
        Ok(parts)
    }
    pub fn endpoints(&self) -> Result<[[f64; 2]; 2], String> {
        let seq = unsafe { (self.context.api.coordinates)(self.context.handle, self.ptr) };
        if seq.is_null() {
            return Err(self.context.error("coordinate sequence"));
        }
        let mut size = 0;
        if unsafe { (self.context.api.coord_size)(self.context.handle, seq, &mut size) } != 1
            || size < 2
        {
            return Err(self.context.error("coordinate size"));
        }
        let mut result = [[0.; 2]; 2];
        for (i, position) in [0, size - 1].into_iter().enumerate() {
            for (axis, function) in [self.context.api.coord_x, self.context.api.coord_y]
                .into_iter()
                .enumerate()
            {
                if unsafe { function(self.context.handle, seq, position, &mut result[i][axis]) }
                    != 1
                    || !result[i][axis].is_finite()
                {
                    return Err(self.context.error("coordinate value"));
                }
            }
        }
        Ok(result)
    }
}
fn predicate(value: c_char, context: &Context, name: &str) -> Result<bool, String> {
    match value {
        0 => Ok(false),
        1 => Ok(true),
        _ => Err(context.error(name)),
    }
}

/// Owning envelope index for retained regional data. No self-referential borrows:
/// this wrapper owns all raw geometries, item storage, tree and its context.
pub(crate) struct BoundsIndex {
    context: Context,
    tree: Raw,
    ids: Vec<i64>,
    items: Vec<usize>,
    geometries: Vec<Raw>,
}
impl Drop for BoundsIndex {
    fn drop(&mut self) {
        // Tree items reference our stable item allocation and geometries. Destroy
        // the tree first; Context finishes only after this Drop completes.
        unsafe {
            (self.context.api.tree_destroy)(self.context.handle, self.tree);
            for ptr in &self.geometries {
                (self.context.api.destroy)(self.context.handle, *ptr);
            }
        }
    }
}
impl BoundsIndex {
    pub(crate) fn new(
        library: &str,
        version: &str,
        entries: &[(i64, [f64; 4])],
    ) -> Result<Self, String> {
        let context = Context::new(library, version)?;
        let tree = unsafe { (context.api.tree_create)(context.handle, 10) };
        if tree.is_null() {
            return Err(context.error("spatial index"));
        }
        let mut result = Self {
            context,
            tree,
            ids: entries.iter().map(|e| e.0).collect(),
            items: (0..entries.len()).collect(),
            geometries: Vec::new(),
        };
        for (i, (_, b)) in entries.iter().enumerate() {
            let g = std::mem::ManuallyDrop::new(result.envelope(*b)?);
            let ptr = g.ptr;
            result.geometries.push(ptr);
            unsafe {
                (result.context.api.tree_insert)(
                    result.context.handle,
                    result.tree,
                    ptr,
                    (&mut result.items[i] as *mut usize).cast(),
                );
            }
        }
        Ok(result)
    }
    fn envelope(&self, b: [f64; 4]) -> Result<Geometry<'_>, String> {
        // STRtree compares envelopes only. The diagonal has the same bounds
        // as the rectangle, including zero-width and zero-height boxes.
        self.context.line(&[[b[0], b[1]], [b[2], b[3]]])
    }
    pub(crate) fn query(&self, b: [f64; 4]) -> Result<Vec<i64>, String> {
        Ok(self
            .query_positions(b)?
            .into_iter()
            .map(|i| self.ids[i])
            .collect())
    }

    pub(crate) fn query_positions(&self, b: [f64; 4]) -> Result<Vec<usize>, String> {
        let target = self.envelope(b)?;
        let mut out = Vec::<usize>::new();
        self.context.errors.borrow_mut().clear();
        unsafe {
            (self.context.api.tree_query)(
                self.context.handle,
                self.tree,
                target.ptr,
                query_item,
                (&mut out as *mut Vec<usize>).cast(),
            );
        }
        if !self.context.errors.borrow().is_empty() {
            return Err(self.context.error("spatial query"));
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wkb_preserves_coordinate_bits_and_counts() {
        let mut bytes = header(2);
        count(&mut bytes, 2).unwrap();
        coords(&mut bytes, &[[0., -0.], [1.25, -2.5]]).unwrap();
        assert_eq!(&bytes[..9], &[1, 2, 0, 0, 0, 2, 0, 0, 0]);
        assert_eq!(&bytes[17..25], &(-0.0f64).to_le_bytes());
        assert!(coords(&mut vec![], &[[f64::NAN, 0.]]).is_err());
    }
}
