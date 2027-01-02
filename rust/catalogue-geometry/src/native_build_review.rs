//! Schema-1 review baselines compatible with Python BuildDeferrals.
use super::*;

const LIMIT: u64 = 64 * 1024 * 1024;

#[derive(Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Decision {
    category: String,
    reason: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Request {
    pub(super) state_path: PathBuf,
    pub(super) decisions: BTreeMap<String, Decision>,
}
fn normalized(path: &Path) -> Result<PathBuf, String> {
    if !path.is_absolute() || path.is_symlink() {
        return Err("review paths must be absolute and not symlinks".into());
    }
    if path.exists() {
        return path.canonicalize().map_err(|e| e.to_string());
    }
    Ok(path
        .parent()
        .ok_or("missing review parent")?
        .canonicalize()
        .map_err(|e| e.to_string())?
        .join(path.file_name().ok_or("missing review filename")?))
}
pub(super) fn validate(r: &Request, output: &Path) -> Result<(), String> {
    let path = normalized(&r.state_path)?;
    if path.starts_with(normalized(output)?)
        || r.decisions.len() > 100_000
        || r.decisions.iter().any(|(id, d)| {
            !identity(id)
                || d.category.is_empty()
                || d.reason.is_empty()
                || d.category.len() > 4096
                || d.reason.len() > 4096
        })
    {
        return Err("invalid native review configuration or state inside output".into());
    }
    Ok(())
}
pub(super) struct State {
    value: Value,
    path: PathBuf,
    _lock: fs::File,
}
impl State {
    fn read(path: &Path) -> Result<Value, String> {
        let value = if path.try_exists().map_err(|e| e.to_string())? {
            if !fs::symlink_metadata(path)
                .map_err(|e| e.to_string())?
                .is_file()
            {
                return Err("review state must be an ordinary file".into());
            }
            let mut bytes = Vec::new();
            fs::File::open(path)
                .map_err(|e| e.to_string())?
                .take(LIMIT + 1)
                .read_to_end(&mut bytes)
                .map_err(|e| e.to_string())?;
            if bytes.len() as u64 > LIMIT {
                return Err("review state byte limit exceeded".into());
            }
            serde_json::from_slice::<Value>(&bytes).map_err(|e| e.to_string())?
        } else {
            json!({"schema_version":1,"rivers":{}})
        };
        if value["schema_version"] != 1 || !value["rivers"].is_object() {
            return Err("invalid schema-1 review state".into());
        }
        Ok(value)
    }

    // Only public reasons enter the plan. Notes stay in the local state file.
    pub(super) fn apply(r: &mut Request, plan: &mut Value) -> Result<(), String> {
        let mut state = Self::read(&normalized(&r.state_path)?)?;
        if let Some(decisions) = state.get_mut("decisions") {
            r.decisions = serde_json::from_value(decisions.take()).map_err(|e| e.to_string())?;
            plan["review"]["decisions"] = json!(r.decisions);
        }
        Ok(())
    }

    pub(super) fn open(r: &Request) -> Result<Self, String> {
        let path = normalized(&r.state_path)?;
        let mut name = path.as_os_str().to_owned();
        name.push(".lock");
        let lock_path = PathBuf::from(name);
        if lock_path.is_symlink() {
            return Err("review lock must not be a symlink".into());
        }
        let lock = fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(lock_path)
            .map_err(|e| e.to_string())?;
        lock.try_lock()
            .map_err(|e| format!("review state is locked: {e:?}"))?;
        let value = Self::read(&path)?;
        if let Some(decisions) = value.get("decisions") {
            if decisions != &json!(r.decisions) {
                return Err(
                    "review decisions changed during build preparation, restart build".into(),
                );
            }
        }
        Ok(Self {
            value,
            path,
            _lock: lock,
        })
    }
    fn save(&self) -> Result<(), String> {
        let bytes = serde_json::to_vec_pretty(&self.value).map_err(|e| e.to_string())?;
        if bytes.len() as u64 >= LIMIT {
            return Err("review state byte limit exceeded".into());
        }
        let mut temp = tempfile::NamedTempFile::new_in(self.path.parent().unwrap())
            .map_err(|e| e.to_string())?;
        use std::io::Write;
        temp.write_all(&bytes).map_err(|e| e.to_string())?;
        temp.write_all(b"\n").map_err(|e| e.to_string())?;
        temp.persist(&self.path).map_err(|e| e.to_string())?;
        Ok(())
    }
    pub(super) fn result(
        &mut self,
        r: &Request,
        store: &Store,
        id: &str,
        name: &str,
    ) -> Result<Option<Value>, String> {
        let Some(decision) = r.decisions.get(id) else {
            return Ok(None);
        };
        let subset;
        let (data, selection) = if store.archive.is_some() {
            subset = store.model_input("region", id)?;
            let order = subset.order.as_ref().ok_or("missing archived order")?;
            (
                &subset,
                crate::regional_subset::Selection {
                    nodes: order.nodes.clone(),
                    ways: order.ways.clone(),
                    relations: order.relations.clone(),
                },
            )
        } else {
            (
                store.datasets["region"].0.as_ref(),
                store.regional_select("region", id)?,
            )
        };
        let fingerprint = crate::dataset_fingerprint::signature(
            data,
            &selection,
            &BTreeMap::new(),
            &json!({"review_schema":1}),
        );
        let first = self.value["rivers"].get(id).is_none();
        if first {
            self.value["rivers"][id] = json!({"data_fingerprint":fingerprint});
            self.save()?;
        }
        let reviewed = self.value["rivers"][id]["data_fingerprint"]
            .as_str()
            .ok_or("invalid review data fingerprint")?;
        let changed = reviewed != fingerprint;
        Ok(Some(json!({"river_id":id,"wikidata_id":id,"name":name,
            "status":if changed {"review_required"} else {"deferred"},
            "category":decision.category,"reason":decision.reason,
            "message":format!("{}{}",if changed {"OSM-Daten geändert; Zurückstellung erneut prüfen. "} else {""},decision.reason),
            "review":{"fingerprint_kind":"loaded_osm_content_sha256",
                "reviewed_data_fingerprint":reviewed,"current_data_fingerprint":fingerprint,
                "data_changed":changed,"baseline_created":first}})))
    }
}
