# Sequential Rust processes for native finalization

Native builds with waterbody or global publication now use a lightweight Rust
supervisor and two sequential child processes. This applies to `--build-rivers`,
`--native-build`, the regional CLI, `make build` and `make incremental`. No new
build option or Python runtime dependency is introduced. Builds without either
publication stage and the isolated diagnostic replay retain their previous path.

The model process imports the PBF, resolves targets, performs QA and area
assignment, and writes the normal per-river artifacts and cache checkpoints.
It writes a complete *model-stage* report with `completed: false` and
`finalization_pending: true`, then exits. The supervisor waits for this exit
before starting the finalization process. Model allocations and allocator arenas
therefore cannot remain resident in the finalization process.

The fresh process validates the report checksum, the original input/runtime
signature, and the successful river artifacts' checksums. It imports the same
PBF again and uses the existing waterbody and website finalizers, including their
content-bound incremental caches. It uses the original river files in place;
there is no diagnostic copy and no change to river calculations or output layout.
The additional import also happens on incremental builds, even if publication
snapshots are subsequently reused.

The large report's QA/batch fields are skipped while the finalizer reads the
checkpoint. The finalizer writes only a publication acknowledgement and exits.
Only then does the supervisor load the full report, combine the publication
results, and atomically write `completed: true`. This keeps the full report tree
out of the finalizer's PBF/geometry working set. Existing failed-river exit codes
are applied after finalization, as before.

## Locking and failure recovery

A persistent `var/locks/.native-run-<hash>.lock` relative to the output's parent
protects the whole invocation, including the gaps between stages. The supervisor
creates the lock directory as needed. The existing output lock
also protects each child stage and the final report replacement. The supervisor
lock is intentionally not deleted: keeping its inode avoids races between
waiting and newly arriving builders. An unlocked leftover lock file is harmless.
For an output named `var`, the lock stays directly in its parent so rollback
cannot remove it. Stop existing builds and restart admin processes when
upgrading because older versions use a different lock location.

If either child fails or is killed, the invocation fails and catchment/notification
wrappers receive that failure through their existing command contract. A failed
finalizer leaves a report with `completed: false` and the completed river
checkpoints. `make incremental` reruns the normal import/selection/cache checks,
reuses unchanged successful rivers, and retries finalization. It does not
blindly trust a prior partial report. Changed inputs, code or rendering options
still invalidate the ordinary caches. A new version of the Rust binary can
therefore require model recomputation on its first build.

The internal `--native-build-stage` entry is for the supervisor and tests;
continue using the normal public build commands. The diagnostic `--finalize-from`
mode remains available for comparing finalizers on completed builds.

## Logging and validation

The log records `isolated models process started/exited` followed by
`isolated finalize process started/exited`, including their PIDs. Finalization
has its own `finalization_import` and `finalization_release_dataset` memory
checkpoints. RSS, peak RSS and swap belong to the process writing each line;
peaks from sequential processes must not be added together.

The completed report records `processes.models`, `processes.finalization` and
`processes.supervisor`, plus `timings.finalization_seconds`,
`timings.finalization_import_seconds` and the supervisor's `timings.total_seconds`.
`timings.model_process_seconds` retains the model worker's former total timer
(excluding its startup and initial input-signature calculation). The total timer
includes orchestration and ends before the final report write, matching the
previous report timing convention.

The motivating DACH diagnostic replay reached about 13.26 GiB peak RSS and
roughly 13.5 MiB swap during finalization, with a 42-second PBF import. Those
measurements demonstrate the separate working set, not a measured guarantee for
this integrated process change. A complete DACH run remains the operational
acceptance test.

After rebuilding the release binary, run from zsh in the repository root:

```sh
cargo build --release --locked --manifest-path rust/catalogue-geometry/Cargo.toml
setopt PIPE_FAIL
env FLUSSDIAGRAMME_NATIVE_TRACE_MEMORY=0 \
  make incremental ARGS="--native-cache-mib auto --jobs auto" \
  2>&1 | tee build-dach-processes.log
printf 'Build exit status: %s\n' "$?"
```

Catchments and upload keep the existing `OUTPUT/site/` layout. This change does
not perform an upload or run catchments inside either Rust child process.
