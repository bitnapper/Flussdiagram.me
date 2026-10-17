//! Serial native selection and model composition. No Python scheduling between stages.
use super::*;
use std::time::Instant;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Job {
    river_id: String,
    save_as: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Configuration {
    start: crate::model_start::Configuration,
    features: crate::model_features::Configuration,
    connections: crate::model_connections::Configuration,
    transfers: crate::model_transfers::Configuration,
    side_networks: crate::model_side_networks::Configuration,
    branches: crate::model_branches::Configuration,
    finalize: crate::model_complete::Configuration,
}
impl Store {
    fn discard_batch_key(&mut self, key: &str) {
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
        include_graph: bool,
    ) -> Result<Value, String> {
        if schema_version != 85 || jobs.len() > 1024 {
            return Err(
                "regional model batch requires schema_version 85 and at most 1024 jobs".into(),
            );
        }
        if !self.datasets.contains_key(key) || !self.regional_indices.contains_key(key) {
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
            for target in [job.save_as.clone(), format!("{}:dataset", job.save_as)] {
                if self.values.contains_key(&target)
                    || self.datasets.contains_key(&target)
                    || !reserved.insert(target)
                {
                    return Err("batch keys must be fresh and distinct".into());
                }
            }
        }
        let mut results = Vec::with_capacity(jobs.len());
        for job in jobs {
            let dataset_key = format!("{}:dataset", job.save_as);
            let mut config = configuration.clone();
            config["start"]["river_id"] = json!(job.river_id);
            let config: Configuration =
                serde_json::from_value(config).map_err(|e| e.to_string())?;
            let mut phase = "selection";
            let mut timings = serde_json::Map::new();
            let mut started = Instant::now();
            let result = (|| -> Result<Value, String> {
                self.regional_subset(key.to_string(), job.river_id.clone(), dataset_key.clone())?;
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                phase = "start";
                started = Instant::now();
                let (data, _, revision) = &self.datasets[&dataset_key];
                let mut state = crate::model_start::build(data, config.start)?;
                state["dataset_snapshot"] = json!({"key":dataset_key,"revision":revision});
                self.put(job.save_as.clone(), state)?;
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                macro_rules! stage {
                    ($name:literal, $module:ident, $config:expr) => {{
                        phase = $name;
                        started = Instant::now();
                        self.with_model(
                            &dataset_key,
                            &job.save_as,
                            job.save_as.clone(),
                            |data, state| crate::$module::build(data, state, $config),
                        )?;
                        timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                    }};
                }
                stage!("features", model_features, config.features);
                stage!("connections", model_connections, config.connections);
                stage!("transfers", model_transfers, config.transfers);
                stage!("side_networks", model_side_networks, config.side_networks);
                stage!("branches", model_branches, config.branches);
                stage!("finalize", model_complete, config.finalize);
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
                if include_graph {
                    result.insert(
                        "graph".into(),
                        fields.remove("graph").ok_or("missing batch graph")?,
                    );
                }
                drop(state);
                let retained = self.put(job.save_as.clone(), Value::Object(result))?;
                timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                Ok(retained)
            })();
            self.discard_batch_key(&dataset_key);
            match result {
                Ok(retained) => results.push(json!({"river_id":job.river_id,"status":"ok",
                    "retained":retained,"phase_seconds":timings})),
                Err(message) => {
                    timings.insert(phase.into(), json!(started.elapsed().as_secs_f64()));
                    self.discard_batch_key(&job.save_as);
                    results.push(json!({"river_id":job.river_id,"status":"error",
                        "error":{"phase":phase,"message":message},"phase_seconds":timings}));
                }
            }
        }
        Ok(json!({"schema_version":85,"execution":"serial","jobs":results}))
    }
}
