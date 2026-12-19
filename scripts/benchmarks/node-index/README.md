# OSM node index benchmark

Compare three indexes from a node ID to a slot in a shared array: the standard
Rust HashMap, a sorted array of 32-bit slot numbers, and
`oxicuda-sketch`'s Bloomier filter. The payload order is deterministically
shuffled so that the sorted index must preserve the same slot mapping as the
other two. Every stored ID is checked before timing. The timed workload is
half known IDs and half distinct absent IDs, identical across variants. A
Bloomier candidate is accepted only when the ID at its slot matches the query.

This is a standalone Linux benchmark. It adds no dependency to the regional
worker and does not measure PBF decoding or coordinate storage.

```bash
osmium cat -t node -f opl extract.osm.pbf -o nodes.opl
manifest=scripts/benchmarks/node-index/Cargo.toml
cargo build --release --locked --manifest-path "$manifest"
bench=scripts/benchmarks/node-index/target/release/flussdiagramme-node-index-bench
for iteration in 1 2 3; do
  for index in hash sorted bloomier; do
    "$bench" "$index" nodes.opl 2000000
  done
done
```

Use a PBF with unique nodes in ascending ID order, such as a standard
non-history extract. Each invocation is a fresh process. `VmRSS` includes
the shared ID array and allocator pages still resident after construction;
`VmHWM` is the process high-water mark through the end of construction.
The pre-build values make the common baseline visible. Lookup timing includes
generating the queries and checking the results.

## Baseline: Liechtenstein, 358,095 nodes

Input: [Geofabrik Liechtenstein](https://download.geofabrik.de/europe/liechtenstein.html),
replication timestamp `2026-11-05T21:23:02Z`, PBF SHA-256
`25e1eeda7db2519b646d9342120e3371c621abdc68c56f9b54072696523aa298`.
Linux x86-64, Rust 1.99.1, osmium 1.16.0, `oxicuda-sketch` 0.5.5.
Medians of three runs, 2 million lookups per run.

| Index | Build | Peak RSS | RSS after build | Lookup |
| --- | ---: | ---: | ---: | ---: |
| HashMap | 11.2 ms | 12.5 MiB | 12.5 MiB | 71 ns |
| Sorted slots | 13.0 ms | 5.3 MiB | 5.3 MiB | 199 ns |
| Bloomier | 269.7 ms | 43.5 MiB | 21.0 MiB | 81 ns |

Pre-build RSS was about 3.9 MiB. All results matched; Bloomier succeeded on the
first seed each time and no raw false positives were observed. This does not
prove that false positives are impossible.

At table factor 1.25, the Bloomier cells themselves account for about 3.4 MiB;
the sorted array adds about 1.4 MiB. The process RSS values are different:
Bloomier construction allocates temporary key pairs and peeling data, and
dropping those allocations does not necessarily return their pages to the OS.
These results favor the sorted slots for reducing peak RAM in this experiment,
with a lookup cost to measure on a representative workload. They do not
estimate the peak of a regional build.
