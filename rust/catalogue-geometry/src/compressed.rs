//! Deterministic gzip for browser artifacts. Enforce input limits after inflation.
use flate2::{read::MultiGzDecoder, write::GzEncoder, Compression};
use std::io::{Read, Write};
use std::path::Path;

pub fn encode(data: &[u8]) -> Result<Vec<u8>, String> {
    let mut stream = GzEncoder::new(Vec::new(), Compression::default());
    stream.write_all(data).map_err(|e| e.to_string())?;
    stream.finish().map_err(|e| e.to_string())
}

pub fn decode(input: impl Read, limit: u64) -> Result<Vec<u8>, String> {
    let mut data = Vec::new();
    MultiGzDecoder::new(input)
        .take(limit.saturating_add(1))
        .read_to_end(&mut data)
        .map_err(|e| format!("invalid gzip artifact: {e}"))?;
    if data.len() as u64 > limit {
        return Err("decoded artifact exceeds input byte limit".into());
    }
    Ok(data)
}

pub fn read(path: &Path, limit: u64) -> Result<Vec<u8>, String> {
    let file = std::fs::File::open(path).map_err(|e| e.to_string())?;
    decode(file, limit).map_err(|e| format!("{}: {e}", path.display()))
}

#[test]
fn roundtrip_and_limit() {
    let data = b"[123,456]";
    let bytes = encode(data).unwrap();
    assert_eq!(bytes, encode(data).unwrap());
    assert_eq!(decode(&bytes[..], 9).unwrap(), data);
    assert!(decode(&bytes[..], 8).is_err());
    assert!(decode(&bytes[..bytes.len() - 1], 9).is_err());
}
