//! Framed sequential requests, retained JSON and native PBF dataset handles.
#[path = "worker_batch.rs"]
mod batch;
#[path = "regional_archive.rs"]
mod regional_archive;
pub(crate) use batch::trace::feature_step;

pub(crate) fn regional_checkpoint(event: &str, details: impl FnOnce() -> Value) {
    if batch::trace::enabled() {
        batch::trace::emit(event, None, details());
    }
}

pub(crate) fn start_checkpoint(event: &str, river_id: &str) {
    if batch::trace::enabled() {
        batch::trace::emit(event, Some(river_id), json!({}));
    }
}
pub(crate) fn graph_checkpoint(event: &str, state: &Value) {
    if batch::trace::enabled() {
        batch::trace::emit(event, state["river_id"].as_str(), json!({}));
    }
}
#[path = "native_build.rs"]
mod native_build;
pub(crate) use native_build::memory::Phase as FinalizationPhase;
pub(crate) use native_build::refresh_website;
#[path = "worker_publication.rs"]
mod publication;
use serde::{de::DeserializeOwned, Deserialize};
use serde_json::{json, Value};
use std::cell::RefCell;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::{BufRead, Read, Write};
use std::path::Path;
thread_local! {static REQUEST:RefCell<Option<Value>>=const{RefCell::new(None)};}
pub(crate) fn read_request<T: DeserializeOwned>() -> Result<T, serde_json::Error> {
    match REQUEST.with(|r| r.borrow_mut().take()) {
        Some(v) => serde_json::from_value(v),
        None => serde_json::from_reader(std::io::stdin().lock()),
    }
}
pub(crate) enum BuildOutput {
    Json(Value),
    File { file: std::fs::File, failed: bool },
}

impl BuildOutput {
    pub(crate) fn print(self) -> Result<bool, String> {
        use std::io::Write;
        let mut out = std::io::BufWriter::new(std::io::stdout().lock());
        let failed = match self {
            Self::Json(report) => {
                if report.get("help").is_some() {
                    return Ok(false);
                }
                serde_json::to_writer(&mut out, &report).map_err(|e| e.to_string())?;
                report["summary"]["failed"].as_u64().unwrap_or(0) > 0
            }
            Self::File { mut file, failed } => {
                std::io::copy(&mut file, &mut out).map_err(|e| e.to_string())?;
                failed
            }
        };
        out.write_all(b"\n")
            .and_then(|_| out.flush())
            .map_err(|e| e.to_string())?;
        Ok(failed)
    }
}

pub(crate) fn build_rivers() -> Result<BuildOutput, String> {
    build_rivers_from_plan(read_request().map_err(|e| e.to_string())?, None)
}
pub(crate) fn validate_river_plan(plan: Value) -> Result<(), String> {
    native_build::validate(&serde_json::from_value(plan).map_err(|e| e.to_string())?)
}
pub(crate) fn build_rivers_from_plan(
    plan: Value,
    cli: Option<bool>,
) -> Result<BuildOutput, String> {
    native_build::processes::run(plan, cli)
}
pub(crate) fn check_runtime(runtime: impl serde::Serialize) -> Result<(), String> {
    native_build::processes::child_output("runtime-check", runtime, std::process::Stdio::null())
}
pub(crate) fn native_build_stage(stage: &str) -> Result<(), String> {
    native_build::processes::stage(stage, read_request().map_err(|e| e.to_string())?)
}
/// Move computed fields into an owned update without cloning their JSON trees.
pub(crate) fn model_fields<const N: usize>(fields: [(&str, Value); N]) -> Value {
    Value::Object(
        fields
            .into_iter()
            .map(|(key, value)| (key.to_string(), value))
            .collect(),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Frame<'a> {
    schema_version: u32,
    id: u64,
    #[serde(borrow)]
    operation: &'a serde_json::value::RawValue,
}
fn one() -> usize {
    1
}
fn yes() -> bool {
    true
}
struct PbfImportOptions {
    index_nodes: bool,
    mode: crate::pbf::ImportMode,
    casefold: HashMap<char, String>,
    whitespace: String,
    preserve_tag_order: bool,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Binding {
    target: String,
    source: String,
    #[serde(default)]
    pointer: String,
}
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Operation {
    AreaFileDataset {
        key: String,
        dataset_key: String,
        schema_version: u32,
        request: Value,
    },
    AreaFileEnrich {
        key: String,
        schema_version: u32,
        request: Value,
    },
    AreaQueryBatch {
        key: String,
        schema_version: u32,
        request: Value,
    },
    AreaIndexPbf {
        key: String,
        schema_version: u32,
        request: Value,
    },
    AreaIndex {
        key: String,
        schema_version: u32,
        request: Value,
    },
    AreaQuery {
        key: String,
        schema_version: u32,
        request: Value,
    },
    ModelJsonFile {
        key: String,
        river_id: String,
        schema_version: u32,
        request: Value,
    },
    ModelSvgFile {
        key: String,
        river_id: String,
        schema_version: u32,
        request: Value,
    },
    Call {
        mode: String,
        request: Value,
        #[serde(default)]
        bindings: Vec<Binding>,
        save_as: Option<String>,
        #[serde(default = "yes")]
        return_result: bool,
    },
    Put {
        key: String,
        value: Value,
    },
    Get {
        key: String,
        #[serde(default)]
        pointer: String,
    },
    ModelGeojsonRoots {
        key: String,
        river_id: String,
        schema_version: u32,
    },
    ModelGeojsonFile {
        key: String,
        river_id: String,
        schema_version: u32,
        dataset: Value,
    },
    ModelGeojson {
        key: String,
        river_id: String,
        schema_version: u32,
        dataset: Value,
    },
    ModelMetadataPlan {
        key: String,
        river_id: String,
        schema_version: u32,
        dataset: Value,
    },
    ModelMetadata {
        key: String,
        river_id: String,
        schema_version: u32,
        dataset: Value,
    },
    ModelQa {
        key: String,
        river_id: String,
        schema_version: u32,
        dataset: Value,
    },
    ModelPublication {
        key: String,
        river_id: String,
        schema_version: u32,
    },
    Drop {
        key: String,
    },
    Stats {},
    Shutdown {},
    ImportPbf {
        key: String,
        paths: Vec<String>,
        osmium_command: String,
        filters: Vec<String>,
        casefold: HashMap<char, String>,
        whitespace: String,
        #[serde(default)]
        preserve_tag_order: bool,
    },
    ImportSubsetFile {
        key: String,
        path: String,
    },
    DatasetSubsetFile {
        key: String,
        path: String,
        node_ids: Vec<i64>,
        way_ids: Vec<i64>,
        relation_ids: Vec<i64>,
    },
    DatasetModelFinalize {
        key: String,
        model_key: String,
        configuration: crate::model_complete::Configuration,
        save_as: String,
    },
    DatasetModelBranches {
        key: String,
        model_key: String,
        configuration: crate::model_branches::Configuration,
        save_as: String,
    },
    DatasetModelSideNetworks {
        key: String,
        model_key: String,
        configuration: crate::model_side_networks::Configuration,
        save_as: String,
    },
    DatasetModelTransfers {
        key: String,
        model_key: String,
        configuration: crate::model_transfers::Configuration,
        save_as: String,
    },
    DatasetModelConnections {
        key: String,
        model_key: String,
        configuration: crate::model_connections::Configuration,
        save_as: String,
    },
    DatasetModelFeatures {
        key: String,
        model_key: String,
        configuration: crate::model_features::Configuration,
        save_as: String,
    },
    DatasetModelStart {
        key: String,
        configuration: crate::model_start::Configuration,
        save_as: String,
    },
    DatasetRecords {
        key: String,
        node_ids: Vec<i64>,
        way_ids: Vec<i64>,
        relation_ids: Vec<i64>,
        #[serde(default)]
        preserve_tag_order: bool,
    },
    DatasetStructuralQa {
        key: String,
        selected_ids: Option<HashSet<String>>,
    },
    DatasetCatalogue {
        key: String,
        generator: Value,
    },
    DatasetWaterbodyPrepare {
        key: String,
        schema_version: u32,
        request: Value,
    },
    DatasetPublicationFile {
        key: String,
        schema_version: u32,
        request: Value,
    },
    DatasetPublicationFiles {
        key: String,
        schema_version: u32,
        river_way_ids: Vec<i64>,
        river_bounds: Vec<[f64; 4]>,
        files: Value,
        input_limit_bytes: u64,
    },
    DatasetPublicationSelect {
        key: String,
        river_way_ids: Vec<i64>,
        river_bounds: Vec<[f64; 4]>,
        extra_node_ids: Vec<i64>,
    },
    DatasetRegionalIndex {
        key: String,
        geos_library: String,
        geos_version: String,
    },
    DatasetRegionalSelect {
        key: String,
        river_id: String,
    },
    DatasetRegionalFingerprint {
        schema_version: u32,
        key: String,
        river_id: String,
        links: Vec<(i64, String)>,
        options: Value,
        include_selection: bool,
    },
    DatasetRegionalSubset {
        key: String,
        river_id: String,
        save_as: String,
    },
    DatasetRegionalModelBatch {
        #[serde(default = "one")]
        workers: usize,
        key: String,
        schema_version: u32,
        jobs: Vec<batch::Job>,
        configuration: Value,
        #[serde(default)]
        include_graph: bool,
        #[serde(default)]
        prepare_qa: bool,
        #[serde(default)]
        prepare_publication: bool,
        #[serde(default)]
        prepare_geojson: bool,
        #[serde(default)]
        prepare_metadata: bool,
    },
    DatasetGraph {
        key: String,
        river_id: String,
        geodesic_runtime: crate::proj_geod::Runtime,
        save_as: Option<String>,
        #[serde(default = "yes")]
        return_result: bool,
    },
}
// Internally tagged serde enums buffer fields, which cannot preserve RawValue
// borrows. Inspect the operation tag before deserializing the selected packet.
enum ParsedOperation<'a> {
    ImportDataset {
        key: String,
        dataset: &'a serde_json::value::RawValue,
    },
    Other(Box<Operation>),
}
fn parse_operation(
    raw: &serde_json::value::RawValue,
) -> Result<ParsedOperation<'_>, serde_json::Error> {
    #[derive(Deserialize)]
    struct Tag {
        op: String,
    }
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Dataset<'a> {
        #[serde(rename = "op")]
        _op: String,
        key: String,
        #[serde(borrow)]
        dataset: &'a serde_json::value::RawValue,
    }
    if serde_json::from_str::<Tag>(raw.get())?.op == "import_dataset" {
        let packet: Dataset<'_> = serde_json::from_str(raw.get())?;
        Ok(ParsedOperation::ImportDataset {
            key: packet.key,
            dataset: packet.dataset,
        })
    } else {
        serde_json::from_str(raw.get()).map(|op| ParsedOperation::Other(Box::new(op)))
    }
}
struct Store {
    model_pool: Option<batch::parallel::Pool>,
    values: BTreeMap<String, (Value, usize)>,
    datasets: BTreeMap<String, (std::sync::Arc<crate::pbf::Imported>, usize, u64)>,
    batch_inputs: BTreeMap<String, Result<batch::InputFile, String>>,
    archive: Option<regional_archive::Archive>,
    regional_indices: BTreeMap<String, crate::regional_subset::Index>,
    regional_bytes: usize,
    area_indices: BTreeMap<String, crate::areas::Index>,
    area_bytes: usize,
    dataset_revision: u64,
    bytes: usize,
    dataset_bytes: usize,
    limit: usize,
}
#[derive(Default)]
struct SerializedBytes(usize);
impl Write for SerializedBytes {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        self.0 = self
            .0
            .checked_add(bytes.len())
            .ok_or_else(|| std::io::Error::other("retained size overflow"))?;
        Ok(bytes.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        Ok(())
    }
}
impl Store {
    fn area_index(&mut self, key: String, schema: u32, request: Value) -> Result<Value, String> {
        if schema != 101
            || key.is_empty()
            || key.len() > 256
            || self.values.contains_key(&key)
            || self.datasets.contains_key(&key)
            || self.area_indices.contains_key(&key)
        {
            return Err("area creation requires schema 101 and a fresh key".into());
        }
        self.check_area_budget(2 * 1024 * 1024)?;
        let request: crate::areas::Request =
            serde_json::from_value(request).map_err(|e| e.to_string())?;
        let bytes = request.estimated_retained_bytes()?;
        self.check_area_budget(bytes)?;
        self.retain_area_index(key, schema, request, bytes)
    }
    fn area_index_pbf(
        &mut self,
        key: String,
        schema: u32,
        request: Value,
    ) -> Result<Value, String> {
        if schema != 103
            || key.is_empty()
            || key.len() > 256
            || self.values.contains_key(&key)
            || self.datasets.contains_key(&key)
            || self.area_indices.contains_key(&key)
        {
            return Err("PBF area creation requires schema 103 and a fresh key".into());
        }
        // Reject impossible reservations before starting osmium. Import scratch
        // is transient, as with dataset imports; the estimate is not an RSS cap.
        self.check_area_budget(2 * 1024 * 1024)?;
        let request = crate::areas::Request::from_pbf(request)?;
        let bytes = request.estimated_retained_bytes()?;
        self.check_area_budget(bytes)?;
        self.retain_area_index(key, schema, request, bytes)
    }
    fn retain_area_index(
        &mut self,
        key: String,
        schema: u32,
        request: crate::areas::Request,
        bytes: usize,
    ) -> Result<Value, String> {
        let index = crate::areas::Index::start(request, bytes)?;
        let report = index.report(&key, schema)?;
        self.area_indices.insert(key, index);
        self.area_bytes += bytes;
        Ok(report)
    }
    fn check_area_budget(&self, bytes: usize) -> Result<(), String> {
        let required = self
            .bytes
            .checked_add(self.dataset_bytes)
            .and_then(|n| n.checked_add(self.regional_bytes))
            .and_then(|n| n.checked_add(self.area_bytes))
            .and_then(|n| n.checked_add(bytes))
            .ok_or("area index total byte accounting overflow")?;
        if required > self.limit {
            const MIB: usize = 1024 * 1024;
            return Err(format!(
                "retained area index byte estimate limit exceeded: budget={} MiB ({} bytes), \
                 required={} MiB ({} bytes), deficit={} MiB; \
                 estimated components: datasets={} bytes, regional_indices={} bytes, \
                 retained_json={} bytes, existing_area_indices={} bytes, new_area_index={} bytes. \
                 Shared retained-data estimate, not process RSS or a full-build prediction.",
                self.limit / MIB,
                self.limit,
                required.div_ceil(MIB),
                required,
                (required - self.limit).div_ceil(MIB),
                self.dataset_bytes,
                self.regional_bytes,
                self.bytes,
                self.area_bytes,
                bytes,
            ));
        }
        Ok(())
    }
    fn put(&mut self, key: String, value: Value) -> Result<Value, String> {
        if key.is_empty() || key.len() > 256 {
            return Err("invalid retained value key".into());
        }
        if self.datasets.contains_key(&key) || self.area_indices.contains_key(&key) {
            return Err("retained key already holds a dataset".into());
        }
        let mut counter = SerializedBytes::default();
        serde_json::to_writer(&mut counter, &value).map_err(|e| e.to_string())?;
        let size = counter.0;
        let old = self.values.get(&key).map_or(0, |v| v.1);
        let total = self
            .bytes
            .checked_sub(old)
            .and_then(|n| n.checked_add(size))
            .ok_or("retained value accounting overflow")?;
        if total
            .checked_add(self.dataset_bytes)
            .and_then(|n| n.checked_add(self.regional_bytes))
            .and_then(|n| n.checked_add(self.area_bytes))
            .is_none_or(|n| n > self.limit)
        {
            return Err("retained JSON byte limit exceeded".into());
        }
        self.values.insert(key.clone(), (value, size));
        self.bytes = total;
        Ok(json!({"key":key,"bytes":size}))
    }
    fn get(&self, key: &str, pointer: &str) -> Result<Value, String> {
        self.values
            .get(key)
            .ok_or("unknown retained value")?
            .0
            .pointer(pointer)
            .cloned()
            .ok_or_else(|| "invalid retained value pointer".into())
    }
    fn result(
        &mut self,
        result: Value,
        save: Option<String>,
        return_result: bool,
    ) -> Result<Value, String> {
        if !return_result {
            let retained = match save {
                Some(key) => Some(self.put(key, result)?),
                None => None,
            };
            return Ok(json!({"retained":retained}));
        }
        let retained = if let Some(key) = save {
            Some(self.put(key, result.clone())?)
        } else {
            None
        };
        Ok(json!({"result":result,"retained":retained}))
    }
    fn call(
        &mut self,
        mode: String,
        mut request: Value,
        bindings: Vec<Binding>,
        save: Option<String>,
        return_result: bool,
    ) -> Result<Value, String> {
        for b in bindings {
            let v = self.get(&b.source, &b.pointer)?;
            *request
                .pointer_mut(&b.target)
                .ok_or("invalid binding target pointer")? = v;
        }
        self.result(execute(&mode, request)?, save, return_result)
    }
    fn import_pbf(
        &mut self,
        key: String,
        paths: Vec<String>,
        command: String,
        filters: Vec<String>,
        options: PbfImportOptions,
        node_dir: Option<&Path>,
    ) -> Result<Value, String> {
        let PbfImportOptions {
            index_nodes,
            mode,
            casefold: folds,
            whitespace: spaces,
            preserve_tag_order,
        } = options;
        if key.is_empty()
            || key.len() > 256
            || (self.values.contains_key(&key) || self.area_indices.contains_key(&key))
        {
            return Err("invalid dataset key or retained key type".into());
        }
        let mut data = crate::pbf::read_with_tag_order(
            paths,
            &command,
            &filters,
            mode,
            preserve_tag_order,
            node_dir,
        )?;
        let spaces: HashSet<char> = spaces.chars().collect();
        for w in data.ways.values_mut() {
            w.name_key =
                crate::pbf::normalize(crate::raw::tag(&w.tags, "name"), &folds, &spaces).into();
        }
        if node_dir.is_some() {
            eprintln!(
                "Rust: regional node table: {} records, {} bytes",
                data.nodes.len(),
                data.nodes.estimated_bytes()
            );
        }
        // Set up the actual lookup mode before the first budget check.
        if index_nodes {
            data.nodes.index_membership()?;
        }
        self.retain_dataset(key, data)
    }
    fn estimated_dataset_bytes(data: &crate::pbf::Imported) -> usize {
        let mut bytes = data
            .nodes
            .retained_bytes()
            .saturating_add(data.ways.table_bytes())
            .saturating_add(data.relations.capacity().saturating_mul(128));
        let tags = |t: &crate::raw::Tags| -> usize {
            t.iter()
                .map(|(k, v)| k.len().saturating_add(v.len()).saturating_add(96))
                .fold(0usize, usize::saturating_add)
        };
        for t in data.node_tags.values() {
            bytes = bytes.saturating_add(tags(t)).saturating_add(64);
        }
        // Count frequent shared allocations once within this dataset only.
        // Rare maps are charged in full per way, keeping the temporary set
        // small even for millions of distinct names. Never divide by the
        // reference count: other datasets may release their references.
        let mut common = HashSet::new();
        for w in data.ways.values() {
            if std::sync::Arc::strong_count(&w.tags) < 32
                || common.insert(std::sync::Arc::as_ptr(&w.tags))
            {
                bytes = bytes.saturating_add(w.tags.shared_bytes());
            }
            // Even mapped sequences can be traversed in full by geometry code.
            bytes = bytes
                .saturating_add(w.nodes.len().saturating_mul(8))
                .saturating_add(w.name_key.allocated_bytes());
        }
        for r in data.relations.values() {
            bytes = bytes
                .saturating_add(tags(&r.tags))
                .saturating_add(r.members.capacity().saturating_mul(80));
            for m in &r.members {
                bytes = bytes
                    .saturating_add(m.kind.capacity())
                    .saturating_add(m.role.as_ref().map_or(0, String::capacity));
            }
        }
        if let Some(o) = &data.order {
            bytes = bytes.saturating_add(
                (o.nodes.capacity() + o.ways.capacity() + o.relations.capacity()).saturating_mul(8),
            );
        }
        if let Some(orders) = &data.tag_orders {
            bytes = bytes.saturating_add(orders.estimated_bytes());
        }
        bytes
    }
    fn empty(limit: usize) -> Self {
        Self {
            values: BTreeMap::new(),
            datasets: BTreeMap::new(),
            batch_inputs: BTreeMap::new(),
            archive: None,
            regional_indices: BTreeMap::new(),
            regional_bytes: 0,
            area_indices: BTreeMap::new(),
            model_pool: None,
            area_bytes: 0,
            dataset_revision: 0,
            bytes: 0,
            dataset_bytes: 0,
            limit,
        }
    }
    fn retain_dataset(&mut self, key: String, data: crate::pbf::Imported) -> Result<Value, String> {
        if key.is_empty()
            || key.len() > 256
            || (self.values.contains_key(&key) || self.area_indices.contains_key(&key))
        {
            return Err("invalid dataset key or retained key type".into());
        }
        let bytes = Self::estimated_dataset_bytes(&data);
        let old = self.datasets.get(&key).map_or(0, |v| v.1);
        let total = self
            .dataset_bytes
            .checked_sub(old)
            .and_then(|n| n.checked_add(bytes))
            .ok_or("dataset accounting overflow")?;
        let old_index = self.regional_indices.get(&key).map_or(0, |i| i.bytes);
        let remaining_indices = self
            .regional_bytes
            .checked_sub(old_index)
            .ok_or("regional index accounting overflow")?;
        let required = total
            .checked_add(self.bytes)
            .and_then(|n| n.checked_add(remaining_indices))
            .and_then(|n| n.checked_add(self.area_bytes))
            .ok_or("dataset accounting overflow")?;
        if required > self.limit {
            return Err(format!(
                "retained dataset byte estimate limit exceeded: required {required} bytes, limit {} bytes (incoming dataset {bytes}, retained nodes {})",
                self.limit, data.nodes.retained_bytes()
            ));
        }
        let counts = data.counts();
        let revision = self
            .dataset_revision
            .checked_add(1)
            .ok_or("dataset revision overflow")?;
        self.regional_indices.remove(&key);
        self.regional_bytes = remaining_indices;
        self.datasets
            .insert(key.clone(), (std::sync::Arc::new(data), bytes, revision));
        self.dataset_revision = revision;
        self.dataset_bytes = total;
        Ok(json!({"key":key,"estimated_bytes":bytes,"dataset_counts":counts}))
    }
    fn regional_index(
        &mut self,
        key: String,
        library: String,
        version: String,
        directory: Option<&Path>,
    ) -> Result<Value, String> {
        let (data, _, revision) = self.datasets.get(&key).ok_or("unknown retained dataset")?;
        if let Some(index) = self.regional_indices.get(&key) {
            if index.library == library && index.version == version {
                return Ok(
                    json!({"key":key,"estimated_bytes":index.bytes,"dataset_revision":revision}),
                );
            }
        }
        let index = crate::regional_subset::Index::new(data, &library, &version, directory)?;
        let old = self.regional_indices.get(&key).map_or(0, |i| i.bytes);
        let bytes = self
            .regional_bytes
            .checked_sub(old)
            .and_then(|n| n.checked_add(index.bytes))
            .ok_or("regional index accounting overflow")?;
        let required = bytes
            .checked_add(self.dataset_bytes)
            .and_then(|n| n.checked_add(self.bytes))
            .and_then(|n| n.checked_add(self.area_bytes))
            .ok_or("regional index total byte accounting overflow")?;
        if required > self.limit {
            const MIB: usize = 1024 * 1024;
            return Err(format!(
                "regional index byte estimate limit exceeded: budget={} MiB ({} bytes), \
                 required={} MiB ({} bytes), deficit={} MiB; \
                 estimated components: datasets={} bytes, regional_indices={} bytes \
                 (new_index={} bytes, replaced_index={} bytes), retained_json={} bytes, \
                 area_indices={} bytes. This is a shared retained-data estimate, not process RSS. \
                 The required value covers this stage only, not later model/area allocations.",
                self.limit / MIB,
                self.limit,
                required.div_ceil(MIB),
                required,
                (required - self.limit).div_ceil(MIB),
                self.dataset_bytes,
                bytes,
                index.bytes,
                old,
                self.bytes,
                self.area_bytes,
            ));
        }
        let result = json!({"key":key,"estimated_bytes":index.bytes,"dataset_revision":revision});
        self.regional_indices.insert(key, index);
        self.regional_bytes = bytes;
        Ok(result)
    }
    fn regional_select(
        &self,
        key: &str,
        river: &str,
    ) -> Result<crate::regional_subset::Selection, String> {
        let data = &self.datasets.get(key).ok_or("unknown retained dataset")?.0;
        self.regional_indices
            .get(key)
            .ok_or("regional dataset index not prepared")?
            .select(data, river)
    }
    fn regional_subset(
        &mut self,
        key: String,
        river: String,
        target: String,
    ) -> Result<Value, String> {
        if key == target {
            return Err("regional subset requires a separate dataset key".into());
        }
        if target.is_empty()
            || target.len() > 256
            || (self.values.contains_key(&target) || self.area_indices.contains_key(&target))
        {
            return Err("invalid dataset key or retained key type".into());
        }
        let data = self.model_input(&key, &river)?;
        self.retain_dataset(target, data)
    }
    fn with_model(
        &mut self,
        key: &str,
        model_key: &str,
        save_as: String,
        compute: impl FnOnce(&crate::pbf::Imported, &Value) -> Result<Value, String>,
    ) -> Result<Value, String> {
        let (data, _, revision) = self.datasets.get(key).ok_or("unknown retained dataset")?;
        let state = &self
            .values
            .get(model_key)
            .ok_or("unknown retained value")?
            .0;
        if state["dataset_snapshot"] != json!({"key":key,"revision":revision}) {
            return Err("model state belongs to a different dataset snapshot".into());
        }
        let updates = compute(data, state)?;
        self.model_updates(model_key, save_as, updates)
    }
    /// Validate the entire update before committing any field or accounting change.
    fn model_updates(
        &mut self,
        source: &str,
        target: String,
        updates: Value,
    ) -> Result<Value, String> {
        let Value::Object(updates) = updates else {
            return Err("invalid model updates".into());
        };
        if target.is_empty() || target.len() > 256 {
            return Err("invalid retained value key".into());
        }
        if self.datasets.contains_key(&target) || self.area_indices.contains_key(&target) {
            return Err("retained key already holds a dataset".into());
        }
        let (state, old_size) = self.values.get(source).ok_or("unknown retained value")?;
        let object = state.as_object().ok_or("invalid retained model object")?;
        let measured = |value: &Value| -> Result<usize, String> {
            let mut count = SerializedBytes::default();
            serde_json::to_writer(&mut count, value).map_err(|e| e.to_string())?;
            Ok(count.0)
        };
        let mut size = *old_size;
        let mut fields = object.len();
        for (key, value) in &updates {
            if let Some(old) = object.get(key) {
                size = size
                    .checked_sub(measured(old)?)
                    .ok_or("retained value accounting overflow")?;
            } else {
                let overhead = measured(&json!(key))?
                    .checked_add(1 + usize::from(fields > 0))
                    .ok_or("retained value accounting overflow")?;
                size = size
                    .checked_add(overhead)
                    .ok_or("retained value accounting overflow")?;
                fields += 1;
            }
            size = size
                .checked_add(measured(value)?)
                .ok_or("retained value accounting overflow")?;
        }
        let replaced = self.values.get(&target).map_or(0, |v| v.1);
        let total = self
            .bytes
            .checked_sub(replaced)
            .and_then(|n| n.checked_add(size))
            .ok_or("retained value accounting overflow")?;
        if total
            .checked_add(self.dataset_bytes)
            .and_then(|n| n.checked_add(self.regional_bytes))
            .and_then(|n| n.checked_add(self.area_bytes))
            .is_none_or(|n| n > self.limit)
        {
            return Err("retained JSON byte limit exceeded".into());
        }
        // Separate destinations preserve their source prefix. The normal native
        // pipeline uses the same key and never clones unchanged state fields.
        if source != target {
            self.values.insert(target.clone(), (state.clone(), size));
        }
        let slot = self
            .values
            .get_mut(&target)
            .ok_or("unknown retained value")?;
        let object = slot
            .0
            .as_object_mut()
            .ok_or("invalid retained model object")?;
        object.extend(updates);
        slot.1 = size;
        self.bytes = total;
        Ok(json!({"retained":{"key":target,"bytes":size}}))
    }
    fn dataset_graph(
        &mut self,
        key: String,
        river: String,
        runtime: crate::proj_geod::Runtime,
        save: Option<String>,
        return_result: bool,
    ) -> Result<Value, String> {
        let data = &self.datasets.get(&key).ok_or("unknown retained dataset")?.0;
        let result = serde_json::to_value(crate::graph::build(data, &river, Some(&runtime))?)
            .map_err(|e| e.to_string())?;
        self.result(result, save, return_result)
    }
}
fn dispatch(mode: &str) -> Result<Value, String> {
    macro_rules! v {
        ($call:expr) => {
            serde_json::to_value($call?).map_err(|e| e.to_string())
        };
    }
    match mode {
        "--graph-main-path" => v!(crate::main_path::run_graph()),
        "--river-svg-document" => v!(crate::river_document::run()),
        "--river-render-plan" => v!(crate::river_render_plan::run()),
        "--radial-svg" => v!(crate::radial_svg::run()),
        "--connected-waterbodies" => v!(crate::connected_waterbodies::run()),
        "--waterbody-publication" => v!(crate::waterbody_publication::run()),
        "--web-catalogue" => v!(crate::catalogue_tiles::run()),
        "--object-index" => v!(crate::object_index::run()),
        "--seo-html" => v!(crate::seo_html::run()),
        "--sitemap" => v!(crate::sitemap::run()),
        "--object-publication" => v!(crate::object_publication::run()),
        "--ordered-json" => v!(crate::artifact_json::run_ordered()),
        "--river-area-view" => v!(crate::area_json::run_view()),
        "--river-area-update" => v!(crate::area_json::run_update()),
        "--river-area-json" => v!(crate::area_json::run()),
        "--raw-ordered-json" => v!(crate::artifact_json::run_raw_ordered()),
        "--compact-ordered-json" => v!(crate::artifact_json::run_compact_ordered()),
        "--artifact-json" => v!(crate::artifact_json::run()),
        "--manifest" => v!(crate::manifest::run()),
        "--river-geojson" => v!(crate::river_geojson::run()),
        "--model-qa" => v!(crate::model_qa::run()),
        "--structural-qa" => v!(crate::structural_qa::run()),
        "--areas" => v!(crate::areas::run()),
        "--osm-metadata" => v!(crate::osm_metadata::run()),
        "--direct-branches" => v!(crate::direct_branches::run()),
        "--side-feature-assembly" => v!(crate::side_feature_assembly::run()),
        "--canal-orientation" => v!(crate::canal_orientation::run()),
        "--branch-topology" => v!(crate::branch_topology::run()),
        "--model-finalize" => v!(crate::model_finalize::run()),
        "--transfers" => v!(crate::transfers::run()),
        "--underground-flags" => v!(crate::underground_flags::run()),
        "--underground-runs" => v!(crate::underground_runs::run()),
        "--side-routes" => v!(crate::side_routes::run()),
        "--side-metadata" => v!(crate::side_metadata::run()),
        "--side-groups" => v!(crate::side_groups::run()),
        "--side-paths" => v!(crate::side_paths::run()),
        "--terminal-assignment" => v!(crate::terminal_context::run()),
        "--transfer-donor" => v!(crate::transfer_donor::run()),
        "--endpoint-connections" => v!(crate::endpoint_connections::run()),
        "--source-formation" => v!(crate::source_classification::run_formation()),
        "--source-description" => v!(crate::source_classification::run_description()),
        "--terminal-waterbodies" => v!(crate::terminal_waterbodies::run()),
        "--polygon-passages" => v!(crate::passage_polygons::run()),
        "--passage-nodes" => v!(crate::passage_nodes::run()),
        "--dam-boundaries" => v!(crate::dam_boundaries::run()),
        "--structure-events" => v!(crate::structure_events::run()),
        "--crossings" => v!(crate::crossings::run()),
        "--network-projection" => v!(crate::network_projection::run()),
        "--path-events" => v!(crate::path_events::run()),
        "--terminal-context" => v!(crate::stem::run(true)),
        "--stem-positions" => v!(crate::stem::run(false)),
        "--main-components" => v!(crate::main_path::run(true)),
        "--main-path" => v!(crate::main_path::run(false)),
        "--graph" => v!(crate::graph::run(false)),
        "--pbf-graph" => v!(crate::graph::run(true)),
        _ => Err("unsupported persistent worker mode".into()),
    }
}
struct RequestGuard;
impl Drop for RequestGuard {
    fn drop(&mut self) {
        REQUEST.with(|r| r.borrow_mut().take());
    }
}
fn with_request<T>(value: Value, run: impl FnOnce() -> T) -> T {
    REQUEST.with(|r| *r.borrow_mut() = Some(value));
    let _guard = RequestGuard;
    run()
}
pub(crate) fn execute(mode: &str, value: Value) -> Result<Value, String> {
    with_request(value, || dispatch(mode))
}
pub(crate) fn serve(limit: usize) -> Result<(), String> {
    if limit == 0 {
        return Err("positive retained byte limit required".into());
    }
    let mut store = Store {
        values: BTreeMap::new(),
        datasets: BTreeMap::new(),
        batch_inputs: BTreeMap::new(),
        archive: None,
        regional_indices: BTreeMap::new(),
        regional_bytes: 0,
        area_indices: BTreeMap::new(),
        model_pool: None,
        area_bytes: 0,
        dataset_revision: 0,
        bytes: 0,
        dataset_bytes: 0,
        limit,
    };
    let stdin = std::io::stdin();
    let mut input = stdin.lock();
    let stdout = std::io::stdout();
    let mut output = stdout.lock();
    let mut last = 0;
    let max = limit.clamp(16 * 1024 * 1024, 512 * 1024 * 1024);
    loop {
        let mut line = Vec::new();
        let read = input
            .by_ref()
            .take((max + 1) as u64)
            .read_until(b'\n', &mut line)
            .map_err(|e| e.to_string())?;
        if read == 0 {
            return Ok(());
        }
        if line.len() > max {
            return Err("worker frame byte limit exceeded".into());
        }
        let (id, result, shutdown) = match serde_json::from_slice::<Frame>(&line) {
            Err(e) => (
                Value::Null,
                Err(format!("invalid worker frame: {e}")),
                false,
            ),
            Ok(f) => {
                let id = json!(f.id);
                if f.schema_version != 1 || f.id <= last {
                    (
                        id,
                        Err("invalid frame schema or non-increasing request ID".into()),
                        false,
                    )
                } else {
                    match parse_operation(f.operation) {
                        Err(e) => (
                            Value::Null,
                            Err(format!("invalid worker frame: {e}")),
                            false,
                        ),
                        Ok(operation) => {
                            last = f.id;
                            let shutdown = matches!(&operation, ParsedOperation::Other(op) if matches!(op.as_ref(),Operation::Shutdown {}));
                            let result = match operation {
                                ParsedOperation::ImportDataset { key, dataset } => {
                                    serde_json::from_str::<crate::dataset_input::Input>(
                                        dataset.get(),
                                    )
                                    .map_err(|e| e.to_string())
                                    .and_then(|input| input.read())
                                    .and_then(|data| store.retain_dataset(key, data))
                                }
                                ParsedOperation::Other(operation) => match *operation {
                                    Operation::ImportSubsetFile { key, path } => {
                                        crate::dataset_transfer::import(
                                            Path::new(&path),
                                            store.limit,
                                        )
                                        .and_then(|data| store.retain_dataset(key, data))
                                    }
                                    Operation::DatasetSubsetFile {
                                        key,
                                        path,
                                        node_ids,
                                        way_ids,
                                        relation_ids,
                                    } => store
                                        .datasets
                                        .get(&key)
                                        .ok_or_else(|| "unknown retained dataset".to_string())
                                        .and_then(|(data, _, _)| {
                                            crate::dataset_transfer::export(
                                                data,
                                                crate::regional_subset::Selection {
                                                    nodes: node_ids,
                                                    ways: way_ids,
                                                    relations: relation_ids,
                                                },
                                                Path::new(&path),
                                            )
                                        }),
                                    Operation::Call {
                                        mode,
                                        request,
                                        bindings,
                                        save_as,
                                        return_result,
                                    } => {
                                        store.call(mode, request, bindings, save_as, return_result)
                                    }
                                    Operation::Put { key, value } => store.put(key, value),
                                    Operation::Get { key, pointer } => store.get(&key, &pointer),
                                    Operation::ModelJsonFile {
                                        key,
                                        river_id,
                                        schema_version,
                                        request,
                                    } => store.model_json_file(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        request,
                                    ),
                                    Operation::ModelSvgFile {
                                        key,
                                        river_id,
                                        schema_version,
                                        request,
                                    } => store.model_svg_file(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        request,
                                    ),
                                    Operation::ModelGeojsonRoots {
                                        key,
                                        river_id,
                                        schema_version,
                                    } => store.model_geojson_roots(&key, &river_id, schema_version),
                                    Operation::ModelGeojsonFile {
                                        key,
                                        river_id,
                                        schema_version,
                                        dataset,
                                    } => store.model_geojson_file(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        dataset,
                                    ),
                                    Operation::ModelGeojson {
                                        key,
                                        river_id,
                                        schema_version,
                                        dataset,
                                    } => store.model_geojson(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        dataset,
                                    ),
                                    Operation::ModelMetadataPlan {
                                        key,
                                        river_id,
                                        schema_version,
                                        dataset,
                                    } => store.model_metadata_plan(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        dataset,
                                    ),
                                    Operation::ModelMetadata {
                                        key,
                                        river_id,
                                        schema_version,
                                        dataset,
                                    } => store.model_metadata(
                                        &key,
                                        &river_id,
                                        schema_version,
                                        dataset,
                                    ),
                                    Operation::ModelQa {
                                        key,
                                        river_id,
                                        schema_version,
                                        dataset,
                                    } => store.model_qa(&key, &river_id, schema_version, dataset),
                                    Operation::ModelPublication {
                                        key,
                                        river_id,
                                        schema_version,
                                    } => store.model_publication(&key, &river_id, schema_version),
                                    Operation::AreaIndexPbf {
                                        key,
                                        schema_version,
                                        request,
                                    } => store.area_index_pbf(key, schema_version, request),
                                    Operation::AreaIndex {
                                        key,
                                        schema_version,
                                        request,
                                    } => store.area_index(key, schema_version, request),
                                    Operation::AreaFileDataset {
                                        key,
                                        dataset_key,
                                        schema_version,
                                        request,
                                    } => {
                                        if schema_version != 106 {
                                            Err("dataset area file enrichment requires schema 106"
                                                .into())
                                        } else {
                                            store
                                                .area_indices
                                                .get(&key)
                                                .ok_or_else(|| {
                                                    "unknown retained area index".to_owned()
                                                })
                                                .and_then(|index| {
                                                    store
                                                        .datasets
                                                        .get(&dataset_key)
                                                        .ok_or_else(|| {
                                                            "unknown retained area source dataset"
                                                                .to_owned()
                                                        })
                                                        .and_then(|(dataset, _, _)| {
                                                            crate::area_json::enrich_dataset(
                                                                request, index, dataset,
                                                            )
                                                        })
                                                })
                                        }
                                    }
                                    Operation::AreaFileEnrich {
                                        key,
                                        schema_version,
                                        request,
                                    } => {
                                        if schema_version != 105 {
                                            Err("area file enrichment requires schema 105".into())
                                        } else {
                                            store
                                                .area_indices
                                                .get(&key)
                                                .ok_or_else(|| {
                                                    "unknown retained area index".to_owned()
                                                })
                                                .and_then(|index| {
                                                    crate::area_json::enrich(request, index)
                                                })
                                        }
                                    }
                                    Operation::AreaQueryBatch {
                                        key,
                                        schema_version,
                                        request,
                                    } => {
                                        if schema_version != 104 {
                                            Err("area batch requires schema 104".into())
                                        } else {
                                            store.area_indices.get(&key).ok_or_else(|| "unknown retained area index".to_owned())
                                                .and_then(|index| index.query_batch(request))
                                                .map(|results| json!({"schema_version":104,"key":key,"results":results}))
                                        }
                                    }
                                    Operation::AreaQuery {
                                        key,
                                        schema_version,
                                        request,
                                    } => {
                                        if schema_version != 102 {
                                            Err("area query requires schema 102".into())
                                        } else {
                                            store.area_indices.get(&key).ok_or_else(||"unknown retained area index".to_owned()).and_then(|index|index.query(request)).map(|result|json!({"schema_version":102,"key":key,"result":result}))
                                        }
                                    }
                                    Operation::Drop { key } => {
                                        let removed = if let Some((_, n, _)) =
                                            store.datasets.remove(&key)
                                        {
                                            store.dataset_bytes -= n;
                                            if let Some(index) = store.regional_indices.remove(&key)
                                            {
                                                store.regional_bytes -= index.bytes;
                                            }
                                            true
                                        } else if let Some(index) = store.area_indices.remove(&key)
                                        {
                                            store.area_bytes -= index.bytes;
                                            drop(index);
                                            true
                                        } else if let Some((_, n)) = store.values.remove(&key) {
                                            store.bytes -= n;
                                            true
                                        } else {
                                            false
                                        };
                                        Ok(json!({"dropped":removed}))
                                    }
                                    Operation::ImportPbf {
                                        key,
                                        paths,
                                        osmium_command,
                                        filters,
                                        casefold,
                                        whitespace,
                                        preserve_tag_order,
                                    } => store.import_pbf(
                                        key,
                                        paths,
                                        osmium_command,
                                        filters,
                                        PbfImportOptions {
                                            index_nodes: false,
                                            casefold,
                                            whitespace,
                                            preserve_tag_order,
                                            mode: crate::pbf::ImportMode::Full,
                                        },
                                        None,
                                    ),
                                    Operation::DatasetModelFeatures {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_features::build(data, state, configuration,None)
                                        },
                                    ),
                                    Operation::DatasetModelFinalize {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_complete::build(data, state, configuration,None)
                                        },
                                    ),
                                    Operation::DatasetModelBranches {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_branches::build(
                                                data,
                                                state,
                                                configuration,
                                                crate::model_branches::ModelInput::CallerSupplied,None,
                                            )
                                        },
                                    ),
                                    Operation::DatasetModelSideNetworks {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_side_networks::build(
                                                data,
                                                state,
                                                configuration,
                                                crate::model_side_networks::ModelInput::CallerSupplied,None,
                                            )
                                        },
                                    ),
                                    Operation::DatasetModelTransfers {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_transfers::build(
                                                data,
                                                state,
                                                configuration,
                                            )
                                        },
                                    ),
                                    Operation::DatasetModelConnections {
                                        key,
                                        model_key,
                                        configuration,
                                        save_as,
                                    } => store.with_model(
                                        &key,
                                        &model_key,
                                        save_as,
                                        |data, state| {
                                            crate::model_connections::build(
                                                data,
                                                state,
                                                configuration,
                                            )
                                        },
                                    ),
                                    Operation::DatasetModelStart {
                                        key,
                                        configuration,
                                        save_as,
                                    } => {
                                        let result = store
                                            .datasets
                                            .get(&key)
                                            .ok_or_else(|| "unknown retained dataset".to_string())
                                            .and_then(|(data, _, revision)| {
                                                let (mut state,_) = crate::model_start::build(
                                                    data,
                                                    configuration,
                                                    crate::model_start::ModelInput::CallerSupplied,
                                                    &mut None,
                                                )?;
                                                state["dataset_snapshot"] =
                                                    json!({"key":key,"revision":revision});
                                                Ok(state)
                                            });
                                        result.and_then(|value| {
                                            store.result(value, Some(save_as), false)
                                        })
                                    }
                                    Operation::DatasetCatalogue { key, generator } => store
                                        .datasets
                                        .get(&key)
                                        .ok_or_else(|| "unknown retained dataset".to_string())
                                        .and_then(|(data, _, _)| {
                                            crate::raw::retained_catalogue(data, generator)
                                        }),
                                    Operation::DatasetStructuralQa { key, selected_ids } => store
                                        .datasets
                                        .get(&key)
                                        .ok_or_else(|| "unknown retained dataset".to_string())
                                        .and_then(|(data, _, _)| {
                                            crate::structural_qa::retained(data, selected_ids, false)
                                        }),
                                    Operation::DatasetRecords {
                                        key,
                                        node_ids,
                                        way_ids,
                                        relation_ids,
                                        preserve_tag_order,
                                    } => store
                                        .datasets
                                        .get(&key)
                                        .ok_or_else(|| "unknown retained dataset".to_string())
                                        .and_then(|(data, _, _)| {
                                            crate::regional_records::records(
                                                data,
                                                node_ids,
                                                way_ids,
                                                relation_ids,
                                                preserve_tag_order,
                                            )
                                        }),
                                    Operation::DatasetWaterbodyPrepare {
                                        key,
                                        schema_version,
                                        request,
                                    } => {
                                        if schema_version != 109 {
                                            Err("retained standing-water preparation requires schema 109".into())
                                        } else {
                                            store.datasets.get(&key).ok_or_else(|| "unknown retained dataset".to_owned())
                                                .and_then(|(data, _, _)| crate::connected_waterbodies::prepare_retained(data, request))
                                                .map(|plan| json!({"schema_version":109,"key":key,"plan":plan}))
                                        }
                                    }
                                    Operation::DatasetPublicationFile {
                                        key,
                                        schema_version,
                                        request,
                                    } => {
                                        if !matches!(schema_version, 108 | 110)
                                            || request["schema_version"].as_u64()
                                                != Some(schema_version as u64)
                                        {
                                            Err("publication file export requires matching schema 108 or 110"
                                                .into())
                                        } else {
                                            store
                                                .datasets
                                                .get(&key)
                                                .ok_or_else(|| {
                                                    "unknown retained dataset".to_owned()
                                                })
                                                .and_then(|(data, _, _)| {
                                                    crate::regional_publication_file::write(
                                                        data, request,
                                                    )
                                                })
                                                .map(|mut value| {
                                                    value["key"] = json!(key);
                                                    value
                                                })
                                        }
                                    }
                                    Operation::DatasetPublicationFiles {
                                        key,
                                        schema_version,
                                        river_way_ids,
                                        river_bounds,
                                        files,
                                        input_limit_bytes,
                                    } => {
                                        if schema_version != 107 {
                                            Err("publication files require schema 107".into())
                                        } else {
                                            store.datasets.get(&key).ok_or_else(|| "unknown retained dataset".to_owned())
                                                .and_then(|(data,_,_)| crate::regional_records::publication_files(data, river_way_ids, river_bounds, files, input_limit_bytes))
                                                .map(|selection| json!({"schema_version":107,"key":key,"selection":selection}))
                                        }
                                    }
                                    Operation::DatasetPublicationSelect {
                                        key,
                                        river_way_ids,
                                        river_bounds,
                                        extra_node_ids,
                                    } => store
                                        .datasets
                                        .get(&key)
                                        .ok_or_else(|| "unknown retained dataset".to_string())
                                        .and_then(|(data, _, _)| {
                                            crate::regional_records::publication(
                                                data,
                                                river_way_ids,
                                                river_bounds,
                                                extra_node_ids,
                                            )
                                        }),
                                    Operation::DatasetRegionalIndex {
                                        key,
                                        geos_library,
                                        geos_version,
                                    } => store.regional_index(key, geos_library, geos_version, None),
                                    Operation::DatasetRegionalSelect { key, river_id } => store
                                        .regional_select(&key, &river_id)
                                        .map(|selection| selection.value()),
                                    Operation::DatasetRegionalFingerprint {
                                        schema_version,
                                        key,
                                        river_id,
                                        links,
                                        options,
                                        include_selection,
                                    } => {
                                        (|| {
                                            if schema_version != 117 {
                                                return Err("regional fingerprint requires schema_version 117".into());
                                            }
                                            let count = links.len();
                                            let links: BTreeMap<_, _> = links.into_iter().collect();
                                            if links.len() != count {
                                                return Err("duplicate fingerprint link ID".into());
                                            }
                                            let selection =
                                                store.regional_select(&key, &river_id)?;
                                            let data = &store.datasets[&key].0;
                                            let signature = crate::dataset_fingerprint::signature(
                                                data, &selection, &links, &options,
                                            );
                                            let mut result = json!({"schema_version":117,"key":key,"river_id":river_id,"signature":signature});
                                            if include_selection {
                                                result["selection"] = selection.value();
                                            }
                                            Ok(result)
                                        })()
                                    }
                                    Operation::DatasetRegionalSubset {
                                        key,
                                        river_id,
                                        save_as,
                                    } => store.regional_subset(key, river_id, save_as),
                                    Operation::DatasetRegionalModelBatch {
                                        workers,
                                        key,
                                        schema_version,
                                        jobs,
                                        configuration,
                                        include_graph,
                                        prepare_qa,
                                        prepare_publication,
                                        prepare_geojson,
                                        prepare_metadata,
                                    } => store.regional_model_batch(
                                        &key,
                                        schema_version,
                                        jobs,
                                        configuration,
                                        batch::Options {
                                            native:false,
                                            include_graph,
                                            prepare_qa,
                                            prepare_publication,
                                            prepare_geojson,
                                            prepare_metadata,
                                        },
                                        workers,
                                    ),
                                    Operation::DatasetGraph {
                                        key,
                                        river_id,
                                        geodesic_runtime,
                                        save_as,
                                        return_result,
                                    } => store.dataset_graph(
                                        key,
                                        river_id,
                                        geodesic_runtime,
                                        save_as,
                                        return_result,
                                    ),
                                    Operation::Stats {} => Ok(
                                        json!({"pid":std::process::id(),"retained_values":store.values.len(),"retained_json_bytes":store.bytes,"retained_json_limit":store.limit,"retained_datasets":store.datasets.len(),"retained_area_indices":store.area_indices.len(),"retained_area_index_estimated_bytes":store.area_bytes,"retained_regional_indices":store.regional_indices.len(),"retained_regional_index_estimated_bytes":store.regional_bytes,"retained_dataset_estimated_bytes":store.dataset_bytes}),
                                    ),
                                    Operation::Shutdown {} => Ok(json!({"shutdown":true})),
                                },
                            };
                            (id, result, shutdown)
                        }
                    }
                }
            }
        };
        let response = match result {
            Ok(result) => json!({"schema_version":1,"id":id,"result":result}),
            Err(error) => json!({"schema_version":1,"id":id,"error":error}),
        };
        serde_json::to_writer(&mut output, &response).map_err(|e| e.to_string())?;
        output
            .write_all(b"\n")
            .and_then(|_| output.flush())
            .map_err(|e| e.to_string())?;
        if shutdown {
            return Ok(());
        }
    }
}

#[cfg(test)]
mod model_update_tests {
    use super::*;
    fn store(limit: usize) -> Store {
        Store {
            values: BTreeMap::new(),
            datasets: BTreeMap::new(),
            batch_inputs: BTreeMap::new(),
            archive: None,
            regional_indices: BTreeMap::new(),
            regional_bytes: 0,
            area_indices: BTreeMap::new(),
            model_pool: None,
            area_bytes: 0,
            dataset_revision: 0,
            bytes: 0,
            dataset_bytes: 0,
            limit,
        }
    }
    fn exact_accounting(s: &Store) {
        let total: usize = s
            .values
            .values()
            .map(|(v, bytes)| {
                assert_eq!(*bytes, serde_json::to_vec(v).unwrap().len());
                *bytes
            })
            .sum();
        assert_eq!(s.bytes, total);
    }
    #[test]
    fn updates_preserve_prefixes_and_exact_utf8_json_accounting() {
        let mut s = store(100_000);
        s.put("prefix".into(), json!({})).unwrap();
        for update in [
            json!({"a":[],"quoted\"key":"Katze 🐈\n"}),
            json!({"a":{"nested":[1,null,"ä"]}}),
            json!({"a":null,"other":true}),
            json!({}),
        ] {
            s.model_updates("prefix", "prefix".into(), update).unwrap();
            exact_accounting(&s);
        }
        let prefix = s.get("prefix", "").unwrap();
        s.put("target".into(), json!({"old":1})).unwrap();
        s.model_updates("prefix", "target".into(), json!({"a":42}))
            .unwrap();
        assert_eq!(s.get("prefix", "").unwrap(), prefix);
        assert_eq!(s.get("target", "/a").unwrap(), json!(42));
        exact_accounting(&s);
    }
    #[test]
    fn limit_failures_preserve_both_destinations_and_accounting() {
        let mut s = store(1000);
        s.put("prefix".into(), json!({"a":"old"})).unwrap();
        s.put("target".into(), json!({"keep":true})).unwrap();
        s.dataset_bytes = 100;
        s.limit = s.bytes + s.dataset_bytes;
        let before = s.bytes;
        let values = s.values.clone();
        for target in ["prefix", "target", "new", ""] {
            assert!(s
                .model_updates(
                    "prefix",
                    target.into(),
                    json!({"a":"x".repeat(1000),"added":true})
                )
                .is_err());
            assert_eq!(s.values, values);
            assert_eq!(s.bytes, before);
        }
        s.model_updates("prefix", "prefix".into(), json!({"a":0}))
            .unwrap();
        exact_accounting(&s);
    }
    #[test]
    fn way_budget_counts_shared_maps_once_and_separate_allocations_individually() {
        use crate::raw::{RawWay, Tags};
        use std::sync::Arc;
        let tags = Arc::new(Tags::from([("name".into(), "Fluss".repeat(30))]));
        let mut data = crate::pbf::Imported {
            nodes: Default::default(),
            ways: (1..=64)
                .map(|id| {
                    (
                        id,
                        RawWay {
                            id,
                            nodes: vec![id, id + 1].into(),
                            tags: tags.clone(),
                            name_key: Default::default(),
                        },
                    )
                })
                .collect(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: None,
        };
        let shared = Store::estimated_dataset_bytes(&data);
        assert!(shared >= data.ways.table_bytes() + 64 * 16 + tags.shared_bytes());
        let independent = Arc::new((*tags).clone());
        let extra = independent.shared_bytes();
        data.ways.get_mut(&1).unwrap().tags = independent;
        assert_eq!(Store::estimated_dataset_bytes(&data), shared + extra);
        assert!(store(shared).retain_dataset("ways".into(), data).is_err());
    }

    #[test]
    fn indexed_file_budget_counts_pages_and_rejects_insufficient_space() {
        let dir = tempfile::tempdir().unwrap();
        let dataset = |indexed| {
            let mut input = crate::node_store::Import::new(Some(dir.path())).unwrap();
            for id in 1..=65536 {
                input
                    .push(crate::Node {
                        id,
                        lon: 1.,
                        lat: 2.,
                    })
                    .unwrap();
            }
            let mut nodes = input.finish().unwrap();
            if indexed {
                nodes.index_membership().unwrap();
            }
            crate::pbf::Imported {
                nodes,
                ways: Default::default(),
                relations: HashMap::new(),
                node_tags: HashMap::new(),
                tag_orders: None,
                order: None,
            }
        };
        let data = dataset(true);
        let budget = data.nodes.retained_bytes();
        assert!(budget > 0 && budget < 65536 * 24);
        let mut s = store(budget);
        s.retain_dataset("data".into(), data).unwrap();
        assert_eq!(s.dataset_bytes, budget);
        assert!(s.retain_dataset("data".into(), dataset(false)).is_err());
        assert_eq!(s.dataset_bytes, budget);
        let err = store(budget - 1)
            .retain_dataset("data".into(), dataset(true))
            .unwrap_err();
        assert!(err.contains(&format!("required {budget} bytes")));
    }

    #[test]
    fn failed_stage_computation_preserves_source() {
        let mut s = store(10000);
        let data = crate::pbf::Imported {
            nodes: Default::default(),
            ways: Default::default(),
            relations: HashMap::new(),
            node_tags: HashMap::new(),
            tag_orders: None,
            order: None,
        };
        s.retain_dataset("data".into(), data).unwrap();
        s.put(
            "model".into(),
            json!({"dataset_snapshot":{"key":"data","revision":1},"keep":[1,2]}),
        )
        .unwrap();
        let values = s.values.clone();
        let bytes = s.bytes;
        assert!(s
            .with_model("data", "model", "model".into(), |_, _| Err(
                "stage failed".into()
            ))
            .is_err());
        assert_eq!(s.values, values);
        assert_eq!(s.bytes, bytes);
    }
}

#[cfg(test)]
mod raw_import_tests {
    use super::*;
    #[test]
    fn dataset_borrows_survive_operation_tag_in_any_position() {
        for raw in [
            r#"{"schema_version":1,"id":9,"operation":{"op":"import_dataset","key":"data","dataset":{"schema_version":82,"nodes":[],"ways":[],"relations":[],"casefold":{},"whitespace":""}}}"#,
            r#"{"schema_version":1,"id":9,"operation":{"dataset":{"schema_version":82,"nodes":[],"ways":[],"relations":[],"casefold":{},"whitespace":""},"key":"data","op":"import_dataset"}}"#,
        ] {
            let frame: Frame<'_> = serde_json::from_str(raw).unwrap();
            assert_eq!(frame.id, 9);
            let ParsedOperation::ImportDataset { key, dataset } =
                parse_operation(frame.operation).unwrap()
            else {
                panic!("wrong operation")
            };
            assert_eq!(key, "data");
            let data = serde_json::from_str::<crate::dataset_input::Input>(dataset.get())
                .unwrap()
                .read()
                .unwrap();
            assert_eq!(data.counts(), json!({"nodes":0,"ways":0,"relations":0}));
        }
    }
    #[test]
    fn bad_dataset_types_remain_operation_errors() {
        for dataset in ["[]", "false", "null", r#"{"schema_version":82}"#] {
            let raw = format!(
                r#"{{"schema_version":1,"id":9,"operation":{{"op":"import_dataset","key":"data","dataset":{dataset}}}}}"#
            );
            let frame: Frame<'_> = serde_json::from_str(&raw).unwrap();
            let ParsedOperation::ImportDataset { dataset, .. } =
                parse_operation(frame.operation).unwrap()
            else {
                panic!("wrong operation")
            };
            assert!(serde_json::from_str::<crate::dataset_input::Input>(dataset.get()).is_err());
        }
    }
}

#[cfg(test)]
mod request_cleanup_tests {
    use super::*;
    #[test]
    fn unwind_clears_unconsumed_request_before_next_job() {
        let result = std::panic::catch_unwind(|| {
            with_request(json!({"previous":"payload"}), || {
                assert!(REQUEST.with(|r| r.borrow().is_some()));
                panic!("deliberate request failure");
            })
        });
        assert!(result.is_err());
        assert!(REQUEST.with(|r| r.borrow().is_none()));
        let next: Value = with_request(json!({"next":true}), || read_request().unwrap());
        assert_eq!(next, json!({"next":true}));
        assert!(REQUEST.with(|r| r.borrow().is_none()));
    }
    #[test]
    fn dispatch_error_clears_unconsumed_request() {
        assert!(execute("--unsupported-test-mode", json!({"unread":true})).is_err());
        assert!(REQUEST.with(|r| r.borrow().is_none()));
    }
}

#[cfg(test)]
mod area_budget_diagnostic_tests {
    use super::*;

    #[test]
    fn area_budget_counts_all_held_components_and_admits_exact_limit() {
        let mut store = Store::empty(100);
        store.dataset_bytes = 30;
        store.regional_bytes = 20;
        store.bytes = 10;
        store.area_bytes = 5;
        assert!(store.check_area_budget(35).is_ok());
        let error = store.check_area_budget(36).unwrap_err();
        for detail in [
            "(100 bytes)",
            "(101 bytes)",
            "datasets=30 bytes",
            "regional_indices=20 bytes",
            "retained_json=10 bytes",
            "existing_area_indices=5 bytes",
            "new_area_index=36 bytes",
        ] {
            assert!(error.contains(detail), "{error}");
        }
        assert_eq!(store.area_bytes, 5);
    }

    #[test]
    fn area_budget_overflow_is_distinct_from_budget_excess() {
        let mut store = Store::empty(usize::MAX);
        store.dataset_bytes = usize::MAX;
        assert_eq!(
            store.check_area_budget(1).unwrap_err(),
            "area index total byte accounting overflow"
        );
    }
}
