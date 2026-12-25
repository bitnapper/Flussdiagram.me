//! Bounded native selection and model composition. No Python scheduling between stages.
#[path = "worker_batch_parallel.rs"]
pub(super) mod parallel;
#[path = "worker_batch_trace.rs"]
pub(super) mod trace;
use super::*;
use std::time::Instant;

// Private spool metadata is available before opening any river dataset.
#[derive(Deserialize, serde::Serialize)]
pub(super) struct InputFile {
    pub(super) path: std::path::PathBuf,
    pub(super) nodes: usize,
}

#[derive(Clone, Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Job {
    pub(super) river_id: String,
    save_as: String,
    #[serde(default)]
    publication: Option<PublicationFile>,
}
#[derive(Clone, Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
struct PublicationFile {
    output_path: std::path::PathBuf,
    record_limit_bytes: u64,
    #[serde(default)]
    geojson_output_path: Option<std::path::PathBuf>,
    #[serde(default)]
    metadata_output_path: Option<std::path::PathBuf>,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Configuration {
    start: crate::model_start::Configuration,
    features: crate::model_features::Configuration,
    connections: crate::model_connections::Configuration,
    transfers: crate::model_transfers::Configuration,
    side_networks: crate::model_side_networks::Configuration,
    branches: crate::model_branches::Configuration,
    finalize: crate::model_complete::Configuration,
}
#[derive(Clone, Copy)]
pub(super) struct Options {
    pub(super) native: bool,
    pub(super) include_graph: bool,
    pub(super) prepare_qa: bool,
    pub(super) prepare_publication: bool,
    pub(super) prepare_geojson: bool,
    pub(super) prepare_metadata: bool,
}
impl Store {
    pub(super) fn discard_batch_key(&mut self, key: &str) {
        if let Some((_, bytes)) = self.values.remove(key) {
            self.bytes -= bytes;
        }
        if let Some((_, bytes, _)) = self.datasets.remove(key) {
            self.dataset_bytes -= bytes;
        }
        if let Some(index) = self.regional_indices.remove(key) {
            self.regional_bytes -= index.bytes;
        }
    }
    pub(super) fn regional_model_batch(
        &mut self,
        key: &str,
        schema_version: u32,
        jobs: Vec<Job>,
        configuration: Value,
        options: Options,
        workers: usize,
    ) -> Result<Value, String> {
        if !(1..=32).contains(&workers)
            || schema_version
                != if options.prepare_metadata {
                    123
                } else if options.prepare_geojson {
                    120
                } else if options.prepare_publication {
                    119
                } else if options.prepare_qa {
                    118
                } else if workers == 1 {
                    85
                } else {
                    86
                }
            || options.prepare_qa && !options.include_graph && !options.native
            || options.prepare_publication && !options.prepare_qa
            || options.prepare_geojson && !options.prepare_publication
            || options.prepare_metadata && !options.prepare_publication
            || jobs.len() > 1024
        {
            return Err(
                "regional model batch requires schema 85/86, schema 118 with QA and graph, or schemas 119/120 with publication files, workers=1..32 and at most 1024 jobs".into(),
            );
        }
        if self.batch_inputs.is_empty()
            && (!self.datasets.contains_key(key)
                || (!self.regional_indices.contains_key(key)
                    && !(key == "region" && self.archive.is_some())))
        {
            return Err("regional model batch requires a prepared retained region".into());
        }
        // Parse before doing work. Never overwrite caller-owned objects, including
        // keys reserved by later jobs. Duplicate river IDs with different keys are allowed.
        serde_json::from_value::<Configuration>(configuration.clone())
            .map_err(|e| e.to_string())?;
        let mut reserved = HashSet::new();
        for job in &jobs {
            if job.river_id.is_empty()
                || job.river_id.len() > 256
                || job.save_as.is_empty()
                || job.save_as.len() > 240
            {
                return Err("invalid batch river ID or result key".into());
            }
            if options.prepare_publication != job.publication.is_some()
                || job
                    .publication
                    .as_ref()
                    .is_some_and(|p| p.record_limit_bytes == 0 || p.record_limit_bytes == u64::MAX)
            {
                return Err(
                    "publication files require schema 119 with QA and a record byte limit".into(),
                );
            }
            if options.prepare_geojson
                != job
                    .publication
                    .as_ref()
                    .is_some_and(|p| p.geojson_output_path.is_some())
            {
                return Err("prepared GeoJSON requires schema 120 and a new output path".into());
            }
            if options.prepare_metadata
                != job
                    .publication
                    .as_ref()
                    .is_some_and(|p| p.metadata_output_path.is_some())
            {
                return Err("prepared metadata requires schema 123 and a new output path".into());
            }
            for target in [job.save_as.clone(), format!("{}:dataset", job.save_as)] {
                if self.values.contains_key(&target)
                    || self.datasets.contains_key(&target)
                    || self.area_indices.contains_key(&target)
                    || !reserved.insert(target)
                {
                    return Err("batch keys must be fresh and distinct".into());
                }
            }
        }
        if workers > 1 {
            return self.parallel_model_batch(key, jobs, configuration, options, workers);
        }
        let mut results = Vec::with_capacity(jobs.len());
        for job in jobs {
            let dataset_key = format!("{}:dataset", job.save_as);
            let started = Instant::now();
            match self.regional_subset(key.to_string(), job.river_id.clone(), dataset_key.clone()) {
                Ok(_) => results.push(self.batch_model(
                    job,
                    dataset_key,
                    &configuration,
                    options,
                    started.elapsed().as_secs_f64(),
                )?),
                Err(message) => results.push(json!({"river_id":job.river_id,"status":"error",
                    "error":{"phase":"selection","message":message},
                    "phase_seconds":{"selection":started.elapsed().as_secs_f64()}})),
            }
        }
        Ok(
            json!({"schema_version":if options.prepare_metadata { 123 } else if options.prepare_geojson {120} else if options.prepare_publication {119} else if options.prepare_qa {118} else {85},"execution":"serial","jobs":results}),
        )
    }
    fn batch_model(
        &mut self,
        job: Job,
        dataset_key: String,
        configuration: &Value,
        options: Options,
        selection_seconds: f64,
    ) -> Result<Value, String> {
        trace::snapshot("model_start", Some(&job.river_id), self);
        let mut config = configuration.clone();
        config["start"]["river_id"] = json!(job.river_id);
        let config: Configuration = serde_json::from_value(config).map_err(|e| e.to_string())?;
        let mut phase = "start";
        let mut empty_main_reason = None;
        let mut timings = serde_json::Map::new();
        timings.insert("selection".into(), json!(selection_seconds));
        let mut started = Instant::now();
        let original_limit = self.limit;
        let mut prepared_qa = None;
        let mut publication = None;
        let mut geojson = None;
        let mut metadata = None;
        let result = (|| -> Result<Value, String> {
            let (data, _, revision) = &self.datasets[&dataset_key];
            let (mut state, graph) = crate::model_start::build(
                data,
                config.start,
                if options.native {
                    crate::model_start::ModelInput::Native
                } else {
                    crate::model_start::ModelInput::BuildBatch
                },
                &mut empty_main_reason,
            )?;
            state["dataset_snapshot"] = json!({"key":dataset_key,"revision":revision});
            // Charge the same serialized size as the full worker graph without
            // allocating its JSON tree. Restore the limit on every exit.
            if let Some(g) = &graph {
                let mut full = SerializedBytes::default();
                let mut metadata = SerializedBytes::default();
                serde_json::to_writer(&mut full, g).map_err(|e| e.to_string())?;
                serde_json::to_writer(&mut metadata, &state["graph"]).map_err(|e| e.to_string())?;
                self.limit = original_limit
                    .checked_sub(full.0.saturating_sub(metadata.0))
                    .ok_or("retained graph exceeds byte limit")?;
            }
            self.put(job.save_as.clone(), state)?;
            timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
            trace::snapshot(phase, Some(&job.river_id), self);
            macro_rules! stage {
                ($name:literal, $module:ident, $config:expr $(, $argument:expr)*) => {{
                    phase = $name;
                    started = Instant::now();
                    self.with_model(
                        &dataset_key,
                        &job.save_as,
                        job.save_as.clone(),
                        |data, state| crate::$module::build(data, state, $config $(, $argument)*),
                    )?;
                    timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                    trace::snapshot(phase, Some(&job.river_id), self);
                }};
            }
            let qa_geos = options.prepare_qa.then(|| {
                (
                    config.features.geos_library.clone(),
                    config.features.geos_version.clone(),
                )
            });
            stage!("features", model_features, config.features, graph.as_ref());
            stage!("connections", model_connections, config.connections);
            stage!("transfers", model_transfers, config.transfers);
            stage!(
                "side_networks",
                model_side_networks,
                config.side_networks,
                crate::model_side_networks::ModelInput::BuildBatch,
                graph.as_ref()
            );
            stage!(
                "branches",
                model_branches,
                config.branches,
                crate::model_branches::ModelInput::BuildBatch,
                graph.as_ref()
            );
            stage!("finalize", model_complete, config.finalize, graph);
            self.limit = original_limit;
            if options.prepare_qa {
                phase = "qa";
                started = Instant::now();
                let state = &self.values[&job.save_as].0;
                prepared_qa = Some(crate::model_qa::build_native(
                    &self.datasets[&dataset_key].0,
                    &state["graph"],
                    &state["model"],
                    &job.river_id,
                    qa_geos,
                )?);
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                trace::snapshot(phase, Some(&job.river_id), self);
            }
            // Only external batch clients consume the raw publication JSONL.
            // Native builds generate GeoJSON and metadata from this live subset.
            if let Some(file) = job.publication.as_ref().filter(|_| !options.native) {
                phase = "publication_records";
                started = Instant::now();
                let state = &self.values[&job.save_as].0;
                let mut ack = crate::batch_publication_records::write(
                    &self.datasets[&dataset_key].0,
                    &state["graph"],
                    &state["model"],
                    &job.river_id,
                    file.output_path.clone(),
                    file.record_limit_bytes,
                )?;
                ack["key"] = json!(job.save_as);
                publication = Some(ack);
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                trace::snapshot(phase, Some(&job.river_id), self);
            }
            if let Some(file) = &job.publication {
                if let Some(path) = &file.geojson_output_path {
                    phase = "geojson";
                    started = Instant::now();
                    let state = &self.values[&job.save_as].0;
                    let mut ack = crate::river_geojson::build_native_file(
                        &self.datasets[&dataset_key].0,
                        &state["model"],
                        &job.river_id,
                        path.clone(),
                        file.record_limit_bytes,
                    )?;
                    ack["key"] = json!(job.save_as);
                    geojson = Some(ack);
                    timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                    trace::snapshot(phase, Some(&job.river_id), self);
                }
            }
            if options.prepare_metadata {
                phase = "metadata";
                started = Instant::now();
                let state = &self.values[&job.save_as].0;
                let file = job.publication.as_ref().unwrap();
                let mut ack = crate::batch_publication_metadata::write(
                    &self.datasets[&dataset_key].0,
                    &state["graph"],
                    &state["model"],
                    prepared_qa.as_ref().unwrap(),
                    &job.river_id,
                    file.metadata_output_path.as_ref().unwrap(),
                    file.record_limit_bytes,
                )?;
                ack["key"] = json!(job.save_as);
                metadata = Some(ack);
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                trace::snapshot(phase, Some(&job.river_id), self);
            }
            phase = "result";
            started = Instant::now();
            // Move only the public results out; release all intermediate state.
            let (mut state, bytes) = self
                .values
                .remove(&job.save_as)
                .ok_or("missing batch state")?;
            self.bytes -= bytes;
            let fields = state.as_object_mut().ok_or("invalid batch state")?;
            let mut result = serde_json::Map::new();
            result.insert(
                "model".into(),
                fields.remove("model").ok_or("missing batch model")?,
            );
            if options.include_graph {
                result.insert(
                    "graph".into(),
                    fields.remove("graph").ok_or("missing batch graph")?,
                );
            }
            drop(state);
            let retained = self.put(job.save_as.clone(), Value::Object(result))?;
            timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
            trace::snapshot(phase, Some(&job.river_id), self);
            Ok(retained)
        })();
        self.limit = original_limit;
        trace::snapshot("before_dataset_release", Some(&job.river_id), self);
        self.discard_batch_key(&dataset_key);
        trace::snapshot("after_dataset_release", Some(&job.river_id), self);
        match result {
            Ok(retained) => {
                let mut row = json!({"river_id":job.river_id,"status":"ok",
                    "retained":retained,"phase_seconds":timings});
                if let Some(qa) = prepared_qa {
                    row["qa"] = qa;
                }
                if let Some(ack) = publication {
                    row["publication"] = ack;
                }
                if let Some(ack) = geojson {
                    row["geojson"] = ack;
                }
                if let Some(ack) = metadata {
                    row["metadata"] = ack;
                }
                Ok(row)
            }
            Err(message) => {
                if metadata.is_some() {
                    let _ = std::fs::remove_file(
                        job.publication
                            .as_ref()
                            .unwrap()
                            .metadata_output_path
                            .as_ref()
                            .unwrap(),
                    );
                }
                if geojson.is_some() {
                    let _ = std::fs::remove_file(
                        job.publication
                            .as_ref()
                            .unwrap()
                            .geojson_output_path
                            .as_ref()
                            .unwrap(),
                    );
                }
                if publication.is_some() {
                    let _ = std::fs::remove_file(&job.publication.as_ref().unwrap().output_path);
                }
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                trace::snapshot(phase, Some(&job.river_id), self);
                self.discard_batch_key(&job.save_as);
                let mut error = json!({"phase":phase,"message":message});
                if let Some(reason) = empty_main_reason {
                    error["category"] = json!(reason);
                }
                Ok(json!({"river_id":job.river_id,"status":"error",
                        "error":error,"phase_seconds":timings}))
            }
        }
    }
}
