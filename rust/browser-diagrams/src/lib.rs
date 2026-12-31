//! Single-use renderer. Each call gets a fresh WASM instance and linear memory.
#![allow(dead_code)]
use serde_json::Value;
mod worker_protocol {
    pub fn read_request<T>() -> Result<T, String> {
        Err("no CLI in browser".into())
    }
}
#[path = "../../catalogue-geometry/src/artifact_json.rs"]
mod artifact_json;
#[path = "../../catalogue-geometry/src/metro_render_plan.rs"]
mod metro_render_plan;
#[path = "../../catalogue-geometry/src/radial_svg.rs"]
mod radial_svg;
#[path = "../../catalogue-geometry/src/river_document.rs"]
mod river_document;
#[path = "../../catalogue-geometry/src/river_render_plan.rs"]
mod river_render_plan;
#[path = "../../catalogue-geometry/src/river_svg.rs"]
mod river_svg;
#[path = "../../catalogue-geometry/src/shared_data.rs"]
mod shared_data;
#[path = "../../catalogue-geometry/src/svg_reuse.rs"]
mod svg_reuse;

#[no_mangle]
pub extern "C" fn allocate(len: usize) -> *mut u8 {
    Box::into_raw(vec![0u8; len].into_boxed_slice()) as *mut u8
}

fn diagram(bytes: &[u8]) -> Result<String, String> {
    let (model, request): (Value, Value) =
        serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    if model["entity_kind"] == "waterbody" {
        let mut data = model;
        data["ports"] = data["diagram"]["ports"].take();
        data["center"] = data["diagram"]["center"].take();
        return radial_svg::publication_svg(
            &data,
            &data["diagram"]["primary_outflow_id"],
            true,
            false,
        );
    }
    let id = model["river_id"]
        .as_str()
        .or_else(|| model["wikidata_id"].as_str())
        .ok_or("missing id")?
        .to_owned();
    let mut result = river_document::retained_file_owned(model, &id, request)?;
    result["svg"]
        .take()
        .as_str()
        .map(str::to_owned)
        .ok_or("missing SVG".into())
}

/// # Safety
/// The caller must pass the buffer returned by allocate with its original length.
#[no_mangle]
pub unsafe extern "C" fn render(ptr: *const u8, len: usize) -> *const u8 {
    let result = diagram(std::slice::from_raw_parts(ptr, len)).unwrap_or_else(|e| e);
    let mut bytes = (result.len() as u32).to_le_bytes().to_vec();
    bytes.extend(result.as_bytes());
    Box::into_raw(bytes.into_boxed_slice()) as *const u8
}
