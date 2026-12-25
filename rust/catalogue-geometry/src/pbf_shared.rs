//! Internal OSMData frames, consumed only by the native snapshot reader.
//! Each source retains its own merge boundary and original string tables.
use super::*;
use osmpbfreader::fileformat::{Blob, BlobHeader};
use protobuf::Message;
use std::io::{BufWriter, Write};

pub(crate) fn supported(paths: &[String], filters: &[String]) -> bool {
    crate::runtime_profile::memory_option("FLUSSDIAGRAMME_NATIVE_PBF")
        && paths
            .iter()
            .all(|p| p.ends_with(".pbf") && !p.ends_with(".osh.pbf"))
        && selection::supported(filters)
}

pub(crate) fn prepare(
    paths: &[String],
    filters: &[String],
    targets: &[String],
    boundaries: bool,
) -> Result<(), String> {
    if paths.len() != targets.len() || !supported(paths, filters) {
        return Err("invalid shared PBF input".into());
    }
    let started = std::time::Instant::now();
    let mut combined = filters.to_vec();
    if boundaries {
        combined.push(BOUNDARY_FILTER.into());
    }
    let mut total = 0;
    for (path, target) in paths.iter().zip(targets) {
        let mut input = File::open(path).map_err(|e| e.to_string())?;
        let mut selection = selection::Selection::scan(&mut input, &combined)?
            .ok_or("unsupported shared PBF filters")?;
        let mut out = BufWriter::new(File::create_new(target).map_err(|e| e.to_string())?);
        for block in OsmPbfReader::new(input).primitive_blocks() {
            let mut block = block.map_err(|e| e.to_string())?;
            for group in &mut block.primitivegroup {
                selection.prune(group, &block.stringtable.s)?;
            }
            block.primitivegroup.retain(|g| {
                !g.nodes.is_empty()
                    || !g.dense.id.is_empty()
                    || !g.ways.is_empty()
                    || !g.relations.is_empty()
            });
            if block.primitivegroup.is_empty() {
                continue;
            }
            let mut blob = Blob::new();
            blob.set_raw(block.write_to_bytes().map_err(|e| e.to_string())?);
            let mut header = BlobHeader::new();
            header.set_type("OSMData".into());
            header.set_datasize(
                i32::try_from(blob.compute_size()).map_err(|_| "oversized PBF frame")?,
            );
            out.write_all(&(header.compute_size() as u32).to_be_bytes())
                .map_err(|e| e.to_string())?;
            header
                .write_to_writer(&mut out)
                .map_err(|e| e.to_string())?;
            blob.write_to_writer(&mut out).map_err(|e| e.to_string())?;
        }
        out.flush().map_err(|e| e.to_string())?;
        total += out.get_ref().metadata().map_err(|e| e.to_string())?.len();
    }
    eprintln!(
        "Rust: shared PBF prepared ({total} bytes) in {:.3}s",
        started.elapsed().as_secs_f64()
    );
    Ok(())
}
