// Bind cached output to its producers, independently of executable layout.
use sha2::{Digest, Sha256};
use std::{env, fs, path::Path, process::Command};

fn add(hash: &mut Sha256, bytes: &[u8]) {
    hash.update((bytes.len() as u64).to_le_bytes());
    hash.update(bytes);
}

fn source(hash: &mut Sha256, path: &Path) {
    if path.is_dir() {
        let mut files: Vec<_> = fs::read_dir(path)
            .unwrap()
            .map(|e| e.unwrap().path())
            .collect();
        files.sort();
        for file in files {
            source(hash, &file);
        }
        return;
    }
    // Only scheduling and instrumentation. New modules participate by default.
    let name = path.to_str().unwrap().replace('\\', "/");
    if matches!(
        name.as_str(),
        "src/native_build_jobs.rs"
            | "src/native_build_verification.rs"
            | "src/native_build_memory.rs"
            | "src/native_build_timings.rs"
            | "src/worker_batch_trace.rs"
    ) {
        return;
    }
    add(hash, name.as_bytes());
    add(hash, &fs::read(path).unwrap());
}

fn main() {
    let mut hash = Sha256::new();
    for path in [
        "build.rs",
        "Cargo.toml",
        "Cargo.lock",
        "native-defaults.json",
        "src",
        "../../src/flussdiagramme/resources/diagram-paint.json",
        "../../src/flussdiagramme/resources/water-feature-rules.json",
        "../../src/flussdiagramme/styles/radial.css",
    ] {
        println!("cargo:rerun-if-changed={path}");
        source(&mut hash, Path::new(path));
    }
    for key in ["TARGET", "PROFILE", "OPT_LEVEL", "CARGO_ENCODED_RUSTFLAGS"] {
        add(&mut hash, env::var(key).unwrap().as_bytes());
    }
    let version = Command::new(env::var_os("RUSTC").unwrap())
        .arg("-vV")
        .output()
        .unwrap();
    assert!(version.status.success());
    add(&mut hash, &version.stdout);
    println!(
        "cargo:rustc-env=WORKER_CONTENT_SHA256={:x}",
        hash.finalize()
    );
}
