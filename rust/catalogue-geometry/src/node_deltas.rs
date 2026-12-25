//! Coordinate blocks for sorted regional imports. The row contains a
//! 16-bit ID delta and two unsigned 20-bit offsets from the block minima.
use super::{Node, Packed, BLOCK, SCALE};

const LIMIT: i64 = 1 << 20;
type Row = [u8; 7];

struct Header {
    id: i64,
    start: usize,
    x: i32,
    y: i32,
}

pub(crate) struct Deltas {
    blocks: Vec<Header>,
    rows: Vec<Row>,
}

fn delta(row: &Row) -> u16 {
    u16::from_le_bytes([row[0], row[1]])
}

impl Header {
    fn decode(&self, row: &Row) -> Node {
        let x = u32::from_le_bytes([row[2], row[3], row[4] & 15, 0]);
        let y = u32::from_le_bytes([row[4], row[5], row[6], 0]) >> 4;
        Node {
            id: self.id + i64::from(delta(row)),
            lon: f64::from(self.x + x as i32) / SCALE,
            lat: f64::from(self.y + y as i32) / SCALE,
        }
    }
}

impl Deltas {
    pub(super) fn new(count: usize) -> Self {
        Self {
            blocks: Vec::new(),
            rows: Vec::with_capacity(count),
        }
    }

    pub(super) fn append(&mut self, mut nodes: &[Node]) -> Option<()> {
        let mut points = [[0i32; 2]; BLOCK];
        while let Some(first) = nodes.first() {
            let mut min = [i32::MAX; 2];
            let mut max = [i32::MIN; 2];
            let mut count = 0;
            for (node, point) in nodes.iter().zip(&mut points) {
                if node.id.abs_diff(first.id) > u16::MAX as u64 {
                    break;
                }
                *point = Packed::coordinates(node)?;
                let lo = [min[0].min(point[0]), min[1].min(point[1])];
                let hi = [max[0].max(point[0]), max[1].max(point[1])];
                if (0..2).any(|axis| i64::from(hi[axis]) - i64::from(lo[axis]) >= LIMIT) {
                    break;
                }
                min = lo;
                max = hi;
                count += 1;
            }
            // Abandon sparse blocks before their directory consumes the
            // five bytes saved per row over the ordinary packed table.
            if self.blocks.len() == self.blocks.capacity() {
                let limit = self.rows.capacity() * 5 / size_of::<Header>();
                if self.blocks.len() >= limit {
                    return None;
                }
                // Bound the final growth step, including unused capacity.
                if self.blocks.len() * 2 > limit {
                    self.blocks.reserve_exact(limit - self.blocks.len());
                }
            }
            self.blocks.push(Header {
                id: first.id,
                start: self.rows.len(),
                x: min[0],
                y: min[1],
            });
            for (node, [x, y]) in nodes[..count].iter().zip(&points) {
                let [a, b] = ((node.id - first.id) as u16).to_le_bytes();
                let dx = x - min[0];
                let dy = y - min[1];
                self.rows.push([
                    a,
                    b,
                    dx as u8,
                    (dx >> 8) as u8,
                    ((dx >> 16) | (dy << 4)) as u8,
                    (dy >> 4) as u8,
                    (dy >> 12) as u8,
                ]);
            }
            nodes = &nodes[count..];
        }
        Some(())
    }

    fn rows(&self, i: usize) -> &[Row] {
        let end = self.blocks.get(i + 1).map_or(self.rows.len(), |b| b.start);
        &self.rows[self.blocks[i].start..end]
    }

    pub(super) fn get(&self, id: i64) -> Option<Node> {
        let i = self.blocks.partition_point(|b| b.id <= id).checked_sub(1)?;
        let header = &self.blocks[i];
        let offset = u16::try_from(id.abs_diff(header.id)).ok()?;
        let rows = self.rows(i);
        let index = rows.binary_search_by_key(&offset, delta).ok()?;
        Some(header.decode(&rows[index]))
    }

    pub(super) fn iter(&self) -> impl Iterator<Item = Node> + '_ {
        self.blocks
            .iter()
            .enumerate()
            .flat_map(|(i, header)| self.rows(i).iter().map(move |row| header.decode(row)))
    }

    pub(super) fn len(&self) -> usize {
        self.rows.len()
    }
    pub(super) fn bytes(&self) -> usize {
        self.blocks.capacity() * size_of::<Header>() + self.rows.capacity() * size_of::<Row>()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_lookup_and_iteration_across_delta_boundaries() {
        let mut nodes = Vec::new();
        for base in [i64::MIN, -50000, i64::MAX - 65536] {
            for i in 0..64 {
                let d = if i == 63 { 65535 } else { i * 2 };
                let x = if i == 20 { LIMIT - 1 } else { i * 7 };
                let y = if i == 30 { LIMIT - 1 } else { i * 13 };
                nodes.push(Node {
                    id: base + d,
                    lon: (x - 1_000_000_000) as f64 / SCALE,
                    lat: (700_000_000 - y) as f64 / SCALE,
                });
            }
            nodes.push(Node {
                id: base + 65536,
                lon: 170.,
                lat: -85.,
            });
        }
        let mut table = Deltas::new(nodes.len());
        table.append(&nodes).unwrap();
        assert_eq!(table.iter().count(), nodes.len());
        for (original, decoded) in nodes.iter().zip(table.iter()) {
            for n in [decoded, table.get(original.id).unwrap()] {
                assert_eq!(original.id, n.id);
                assert_eq!(original.lon.to_bits(), n.lon.to_bits());
                assert_eq!(original.lat.to_bits(), n.lat.to_bits());
            }
        }
        for id in [i64::MIN + 1, -50001, -49999, 50000, i64::MAX - 2] {
            assert!(table.get(id).is_none());
        }
    }

    #[test]
    fn sparse_or_inexact_coordinates_use_fallback() {
        let rows: Vec<_> = (0..256)
            .map(|id| Node {
                id,
                lon: (id % 2) as f64 * LIMIT as f64 / SCALE,
                lat: 1.,
            })
            .collect();
        assert!(Deltas::new(rows.len()).append(&rows).is_none());
        for lon in [-0., 1e-12, f64::INFINITY] {
            assert!(Deltas::new(100)
                .append(&[Node {
                    id: 1,
                    lon,
                    lat: 1.
                }])
                .is_none());
        }
    }
}
