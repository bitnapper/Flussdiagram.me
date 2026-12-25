//! Private handoff between two invocations of the same executable. The parent
//! owns the anonymous file and passes its duplicate as the child's stdout.
use super::*;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};

#[derive(Serialize, Deserialize)]
struct Directory {
    signature: String,
    bytes: usize,
    records: Vec<AreaRecord>,
    bounds: Vec<[f64; 4]>,
    offsets: Vec<u64>,
}

pub(super) struct Prepared {
    file: File,
    directory: Directory,
}

pub(crate) fn prepare(value: Value) -> Result<(), String> {
    let request = Request::from_pbf(value)?;
    let signature = request.source_signature()?;
    let bytes = request.estimated_retained_bytes()?;
    with_index(request, |_, records, mut polygons| {
        let bounds = polygons
            .shapes
            .iter()
            .map(Geometry::bounds)
            .collect::<Result<Vec<_>, _>>()?;
        let source = polygons
            .archive
            .as_mut()
            .ok_or("area preparation requires area archive")?;
        source.rewind().map_err(|e| e.to_string())?;
        let mut output = std::io::BufWriter::new(std::io::stdout().lock());
        let size = std::io::copy(source, &mut output).map_err(|e| e.to_string())?;
        let directory = Directory {
            signature,
            bytes,
            records,
            bounds,
            offsets: polygons.offsets,
        };
        serde_json::to_writer(&mut output, &directory).map_err(|e| e.to_string())?;
        output
            .write_all(&size.to_le_bytes())
            .and_then(|_| output.flush())
            .map_err(|e| e.to_string())?;
        eprintln!(
            "Rust: prepared {} boundary polygons, {size} WKB bytes",
            directory.records.len()
        );
        Ok(())
    })
}

impl Prepared {
    fn read(mut file: File) -> Result<Self, String> {
        let end = file.seek(SeekFrom::End(-8)).map_err(|e| e.to_string())?;
        let mut footer = [0; 8];
        file.read_exact(&mut footer).map_err(|e| e.to_string())?;
        let start = u64::from_le_bytes(footer);
        if start >= end {
            return Err("invalid area directory position".into());
        }
        file.seek(SeekFrom::Start(start))
            .map_err(|e| e.to_string())?;
        let directory: Directory =
            serde_json::from_reader(std::io::BufReader::new((&file).take(end - start)))
                .map_err(|e| e.to_string())?;
        if directory.records.len() != directory.bounds.len()
            || directory.offsets.len() != directory.records.len() + 1
            || directory.offsets.first() != Some(&0)
            || directory.offsets.last() != Some(&start)
            || directory.offsets.windows(2).any(|p| p[0] >= p[1])
        {
            return Err("invalid prepared polygon offsets".into());
        }
        Ok(Self { file, directory })
    }

    pub(super) fn restore(
        self,
        context: &Context,
    ) -> Result<(Vec<AreaRecord>, Polygons<'_>), String> {
        let mut shapes = Vec::with_capacity(self.directory.bounds.len());
        for [x, y, u, v] in self.directory.bounds {
            shapes.push(context.line(&[[x, y], [u, v]])?);
        }
        Ok((
            self.directory.records,
            Polygons {
                shapes,
                archive: Some(self.file),
                offsets: self.directory.offsets,
            },
        ))
    }
}

impl Request {
    pub(crate) fn prepared(file: File, features: &Value) -> Result<(Self, String, usize), String> {
        let prepared = Prepared::read(file)?;
        let signature = prepared.directory.signature.clone();
        let bytes = prepared.directory.bytes;
        let mut request:Request=serde_json::from_value(json!({
            "schema_version":44,"geos_library":features["geos_library"],"geos_version":features["geos_version"],
            "nodes":[],"ways":[],"relations":[],"mode":"index","coordinates":[]
        })).map_err(|e|e.to_string())?;
        request.prepared = Some(prepared);
        Ok((request, signature, bytes))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn snapshot(offsets: Vec<u64>) -> File {
        let mut file = tempfile::tempfile().unwrap();
        file.write_all(&[1, 2, 3]).unwrap();
        let directory = Directory {
            signature: "test".into(),
            bytes: 42,
            records: vec![record(
                "way",
                1,
                &HashMap::from([("name".into(), "A".into())]),
                "test",
            )],
            bounds: vec![[0., 0., 1., 1.]],
            offsets,
        };
        serde_json::to_writer(&mut file, &directory).unwrap();
        file.write_all(&3u64.to_le_bytes()).unwrap();
        file
    }

    #[test]
    fn handoff_rejects_truncation_and_invalid_ranges() {
        let file = snapshot(vec![0, 3]);
        file.set_len(4).unwrap();
        assert!(Prepared::read(file).is_err());
        for offsets in [vec![0, 4], vec![1, 3], vec![0, 1, 3], vec![]] {
            assert!(Prepared::read(snapshot(offsets)).is_err());
        }
        let prepared = Prepared::read(snapshot(vec![0, 3])).unwrap();
        assert_eq!(prepared.directory.records[0].name.as_deref(), Some("A"));
    }
}
