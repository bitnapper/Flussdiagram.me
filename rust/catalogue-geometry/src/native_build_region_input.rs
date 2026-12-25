//! Anonymous, single-use input for the regional index. The importing process
//! exits before the index process opens the stream. Decode ways individually
//! and keep their node sequences in the normal file-backed blocks.
use super::*;
use crate::{
    node_store::Nodes,
    pbf::{Imported, SnapshotWays},
    regional_source::{Records, Source},
};
use std::io::{self, BufReader, BufWriter, Read, Seek, Write};

type Summary = (Region, Vec<String>, usize);

pub(super) fn write(
    out: impl Write,
    data: &Imported,
    originals: Source,
    summary: Summary,
) -> io::Result<()> {
    let mut out = BufWriter::with_capacity(256 * 1024, out);
    out.write_all(&(data.nodes.len() as u64 * 24).to_le_bytes())?;
    data.nodes.write_coordinates(&mut out)?;
    originals.ways.export(&mut out)?;
    originals.relations.export(&mut out)?;
    serde_json::to_writer(
        &mut out,
        &(
            &data.ways,
            &data.relations,
            &data.node_tags,
            &data.tag_orders,
            &data.order,
            summary,
        ),
    )?;
    out.flush()
}

fn decode(mut file: fs::File, root: &Path) -> io::Result<(Imported, Source, Summary)> {
    file.rewind()?;
    let mut input = BufReader::with_capacity(256 * 1024, file);
    let mut header = [0; 8];
    input.read_exact(&mut header)?;
    let len = u64::from_le_bytes(header);
    let mut nodes = if len == 0 {
        Nodes::default()
    } else {
        let mut coords = tempfile::tempfile_in(root)?;
        if len % 24 != 0 || io::copy(&mut (&mut input).take(len), &mut coords)? != len {
            return Err(io::Error::other("invalid regional index coordinates"));
        }
        Nodes::from_source(coords)?
    };
    let original_ways = Records::restore(root, &mut input)?;
    let original_relations = Records::restore(root, &mut input)?;
    let (SnapshotWays(ways), relations, node_tags, tag_orders, order, summary) =
        serde_json::from_reader(input)?;
    // Look up coordinates through bounded pages and stream the original
    // sorted file directly into the archive after selection.
    nodes.index_membership().map_err(io::Error::other)?;
    Ok((
        Imported {
            nodes,
            ways,
            relations,
            node_tags: Default::default(),
            tag_orders,
            order,
        },
        Source {
            ways: original_ways,
            relations: original_relations,
            node_tags,
        },
        summary,
    ))
}

pub(super) fn restore(
    file: fs::File,
    root: &Path,
    store: &mut Store,
) -> Result<(Region, Vec<String>, usize, Source), String> {
    let (data, originals, (region, ids, workers)) =
        decode(file, root).map_err(|e| format!("reading regional index input: {e}"))?;
    if data.counts() != region.imported["dataset_counts"] {
        return Err("regional index input counts changed".into());
    }
    store.regional_bytes += originals.tag_bytes();
    store.retain_dataset("region".into(), data)?;
    Ok((region, ids, workers, originals))
}
