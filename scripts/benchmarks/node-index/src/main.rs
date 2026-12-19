use oxicuda_sketch::membership::bloomier::BloomierFilter;
use std::env;
use std::fs::{self, File};
use std::hint::black_box;
use std::io::{self, BufRead, BufReader};
use std::time::Instant;

enum Index {
    Hash(std::collections::HashMap<u64, u32>),
    Sorted(Vec<u32>),
    Bloomier(BloomierFilter),
}

fn random(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9e3779b97f4a7c15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

fn load_ids(path: &str) -> Result<Vec<u64>, Box<dyn std::error::Error>> {
    let mut input = BufReader::new(File::open(path)?);
    let mut line = String::new();
    let mut ids = Vec::new();
    while input.read_line(&mut line)? != 0 {
        let field = line
            .split_ascii_whitespace()
            .next()
            .and_then(|field| field.strip_prefix('n'))
            .ok_or("expected node-only OPL input")?;
        ids.push(field.parse()?);
        line.clear();
    }
    if ids.is_empty() || ids.len() > u32::MAX as usize {
        return Err("expected 1..=u32::MAX nodes".into());
    }
    if ids.windows(2).any(|pair| pair[0] >= pair[1]) {
        return Err("expected unique node IDs in ascending order".into());
    }
    // The payload order is deliberately not ID order. All indexes must map
    // to the same slot, even if the original PBF was sorted by ID.
    let mut seed = 42;
    for end in (1..ids.len()).rev() {
        let slot = (random(&mut seed) % (end as u64 + 1)) as usize;
        ids.swap(slot, end);
    }
    ids.shrink_to_fit();
    Ok(ids)
}

fn memory_kib() -> io::Result<(u64, u64)> {
    let status = fs::read_to_string("/proc/self/status")?;
    let field = |name: &str| {
        status
            .lines()
            .find_map(|line| line.strip_prefix(name))
            .and_then(|line| line.split_ascii_whitespace().next())
            .and_then(|value| value.parse().ok())
            .ok_or_else(|| io::Error::other(format!("missing {name} in /proc/self/status")))
    };
    Ok((field("VmRSS:")?, field("VmHWM:")?))
}

impl Index {
    fn build(kind: &str, ids: &[u64]) -> Result<(Self, usize), Box<dyn std::error::Error>> {
        match kind {
            "hash" => {
                let mut map = std::collections::HashMap::with_capacity(ids.len());
                map.extend(ids.iter().enumerate().map(|(slot, &id)| (id, slot as u32)));
                Ok((Self::Hash(map), 1))
            }
            "sorted" => {
                let mut slots: Vec<u32> = (0..ids.len() as u32).collect();
                slots.sort_unstable_by_key(|&slot| ids[slot as usize]);
                Ok((Self::Sorted(slots), 1))
            }
            "bloomier" => {
                let pairs: Vec<_> = ids
                    .iter()
                    .enumerate()
                    .map(|(slot, &id)| (id, slot as u64))
                    .collect();
                let bits = (usize::BITS - (ids.len() - 1).leading_zeros()).max(1);
                for attempt in 1..=20 {
                    match BloomierFilter::build(&pairs, 1.25, 3, bits, attempt as u64) {
                        Ok(filter) => return Ok((Self::Bloomier(filter), attempt)),
                        Err(oxicuda_sketch::SketchError::NotConverged { .. }) => continue,
                        Err(error) => return Err(error.into()),
                    }
                }
                Err("Bloomier construction did not converge after 20 seeds".into())
            }
            _ => Err("index must be hash, sorted or bloomier".into()),
        }
    }

    fn lookup(&self, ids: &[u64], key: u64) -> (Option<u32>, bool) {
        match self {
            Self::Hash(map) => (map.get(&key).copied(), false),
            Self::Sorted(slots) => (
                slots
                    .binary_search_by_key(&key, |&slot| ids[slot as usize])
                    .ok()
                    .map(|index| slots[index]),
                false,
            ),
            Self::Bloomier(filter) => match filter.get(key) {
                Some(slot) if ids.get(slot as usize) == Some(&key) => (Some(slot as u32), false),
                Some(_) => (None, true),
                None => (None, false),
            },
        }
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    let [_, kind, input, query_count] = args.as_slice() else {
        return Err(
            "usage: flussdiagramme-node-index-bench hash|sorted|bloomier NODES.opl QUERIES".into(),
        );
    };
    let query_count: u64 = query_count.parse()?;
    if query_count < 2 || query_count % 2 != 0 {
        return Err("QUERIES must be an even number >= 2".into());
    }
    let ids = load_ids(input)?;
    let first_miss = ids
        .iter()
        .max()
        .and_then(|id| id.checked_add(query_count))
        .ok_or("node ID overflow")?;
    let (rss_before, peak_before) = memory_kib()?;
    let start = Instant::now();
    let (index, attempts) = Index::build(kind, &ids)?;
    let build_ms = start.elapsed().as_secs_f64() * 1e3;
    let (rss_after, peak_after) = memory_kib()?;
    for (slot, &id) in ids.iter().enumerate() {
        assert_eq!(index.lookup(&ids, id).0, Some(slot as u32));
    }

    let start = Instant::now();
    let mut seed = 123;
    let mut rejected = 0;
    for i in 0..query_count {
        let slot = (random(&mut seed) % ids.len() as u64) as usize;
        let (key, expected) = if i % 2 == 0 {
            (ids[slot], Some(slot as u32))
        } else {
            (first_miss - i, None)
        };
        let (found, false_positive) = index.lookup(&ids, black_box(key));
        assert_eq!(found, expected);
        rejected += u64::from(false_positive);
    }
    let lookup_ns = start.elapsed().as_secs_f64() * 1e9 / query_count as f64;

    println!("{{\"index\":\"{kind}\",\"nodes\":{},\"queries\":{query_count},\"build_ms\":{build_ms:.3},\"rss_before_kib\":{rss_before},\"rss_after_kib\":{rss_after},\"peak_before_kib\":{peak_before},\"peak_after_build_kib\":{peak_after},\"lookup_ns\":{lookup_ns:.2},\"build_attempts\":{attempts},\"rejected_false_positives\":{rejected}}}", ids.len());
    Ok(())
}
