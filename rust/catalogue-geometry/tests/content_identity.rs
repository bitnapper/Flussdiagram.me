// Exercise the same source traversal as Cargo's build script.
include!("../build.rs");

#[test]
fn scheduling_is_excluded_but_verification_rules_are_inputs() {
    let empty = Sha256::new().finalize();
    for file in [
        "src/native_build_jobs.rs",
        "src/native_build_verification.rs",
        "src/native_build_memory.rs",
        "src/native_build_timings.rs",
        "src/worker_batch_trace.rs",
    ] {
        assert!(Path::new(file).is_file(), "{file}");
        let mut hash = Sha256::new();
        source(&mut hash, Path::new(file));
        assert_eq!(hash.finalize(), empty, "{file}");
    }
    for file in [
        "build.rs",
        "src/native_build_noop.rs",
        "src/native_build_cache.rs",
        "src/native_build_publication.rs",
        "src/native_build.rs",
    ] {
        let mut hash = Sha256::new();
        source(&mut hash, Path::new(file));
        let mut expected = Sha256::new();
        add(&mut expected, file.as_bytes());
        add(&mut expected, &fs::read(file).unwrap());
        assert_eq!(hash.finalize(), expected.finalize(), "{file}");
    }
}
