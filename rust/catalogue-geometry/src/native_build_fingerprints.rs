//! A build-local helper thread for read-only source fingerprint calculation.
use super::links::Links;
use crate::{dataset_fingerprint, pbf::Imported, regional_subset::Selection};
use std::sync::{
    mpsc::{self, Receiver, SyncSender},
    Arc,
};
use std::thread::{self, JoinHandle};
use std::time::Instant;

pub(super) const GROUP_SIZE: usize = 4;
type Pair = [Option<Job>; GROUP_SIZE / 2];

pub(super) struct Job {
    id: String,
    selection: Selection,
    result: Option<Result<String, String>>,
    seconds: f64,
}
impl Job {
    pub(super) fn new(id: &str, selection: Selection) -> Self {
        Self {
            id: id.into(),
            selection,
            result: None,
            seconds: 0.0,
        }
    }

    pub(super) fn finish(self) -> Result<(Selection, String, f64), String> {
        let signature = self.result.ok_or("missing native river fingerprint")??;
        Ok((self.selection, signature, self.seconds))
    }
}

pub(super) struct Source {
    data: Arc<Imported>,
    links: Arc<Links>,
    context: String,
}
impl Source {
    pub(super) fn new(data: Arc<Imported>, links: Arc<Links>, context: String) -> Self {
        Self {
            data,
            links,
            context,
        }
    }

    fn calculate(&self, job: &mut Job) {
        let started = Instant::now();
        job.result = Some(dataset_fingerprint::native_river(
            &self.data,
            &job.selection,
            &job.id,
            &self.context,
            |way| self.links.target(way),
        ));
        job.seconds = started.elapsed().as_secs_f64();
    }

    pub(super) fn start_worker(self: &Arc<Self>) -> Result<Worker, String> {
        let source = Arc::clone(self);
        let (input, jobs) = mpsc::sync_channel::<Pair>(1);
        let (results, output) = mpsc::sync_channel(1);
        let handle = thread::Builder::new()
            .name("river-fingerprint".into())
            .spawn(move || {
                for mut pair in jobs {
                    for job in pair.iter_mut().flatten() {
                        source.calculate(job);
                    }
                    if results.send(pair).is_err() {
                        break;
                    }
                }
            })
            .map_err(|err| format!("native fingerprint thread start failed: {err}"))?;
        Ok(Worker {
            input: Some(input),
            output,
            handle: Some(handle),
        })
    }

    pub(super) fn calculate_group(
        &self,
        worker: Option<&Worker>,
        jobs: &mut [Option<Job>; GROUP_SIZE],
    ) -> Result<(), String> {
        let Some(worker) = worker.filter(|_| {
            jobs.iter().step_by(2).any(Option::is_some)
                && jobs.iter().skip(1).step_by(2).any(Option::is_some)
        }) else {
            for job in jobs.iter_mut().flatten() {
                self.calculate(job);
            }
            return Ok(());
        };
        let pair = std::array::from_fn(|i| jobs[2 * i + 1].take());
        worker
            .input
            .as_ref()
            .ok_or("native fingerprint thread input closed")?
            .send(pair)
            .map_err(|_| "native fingerprint thread input disconnected")?;
        for job in jobs.iter_mut().step_by(2).flatten() {
            self.calculate(job);
        }
        let pair = worker
            .output
            .recv()
            .map_err(|_| "native fingerprint thread output disconnected")?;
        for (slot, job) in jobs.iter_mut().skip(1).step_by(2).zip(pair) {
            *slot = job;
        }
        Ok(())
    }
}

pub(super) struct Worker {
    input: Option<SyncSender<Pair>>,
    output: Receiver<Pair>,
    handle: Option<JoinHandle<()>>,
}
impl Drop for Worker {
    fn drop(&mut self) {
        drop(self.input.take());
        // At most one pair is in flight. The output channel can hold it even
        // if the caller returns early before receiving the result.
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn worker_preserves_fingerprints_and_slots_across_groups() {
        let mut configuration = serde_json::json!({"finalize":{"way_river_ids":[]}});
        let data = Arc::new(Imported {
            nodes: (1..=4)
                .map(|id| {
                    (
                        id,
                        crate::Node {
                            id,
                            lon: 10.0 + id as f64,
                            lat: 51.0,
                        },
                    )
                })
                .collect(),
            ways: Default::default(),
            relations: Default::default(),
            node_tags: Default::default(),
            tag_orders: None,
            order: None,
        });
        let source = Arc::new(Source::new(
            data,
            Arc::new(Links::take(&mut configuration).unwrap()),
            "test context".into(),
        ));
        let worker = source.start_worker().unwrap();
        for present in [
            [true, true, true, true],
            [false, true, true, false],
            [false, true, false, true],
            [true, false, false, false],
            [false; GROUP_SIZE],
        ] {
            let make_jobs = || {
                std::array::from_fn(|i| {
                    present[i].then(|| {
                        Job::new(
                            &format!("Q{}", i + 1),
                            Selection {
                                nodes: vec![i as i64 + 1],
                                ways: vec![],
                                relations: vec![],
                            },
                        )
                    })
                })
            };
            let mut serial = make_jobs();
            let mut parallel = make_jobs();
            source.calculate_group(None, &mut serial).unwrap();
            source
                .calculate_group(Some(&worker), &mut parallel)
                .unwrap();
            let digest_and_nodes = |jobs: [Option<Job>; GROUP_SIZE]| {
                jobs.map(|job| {
                    job.map(|job| {
                        let (selection, digest, _) = job.finish().unwrap();
                        (selection.nodes, digest)
                    })
                })
            };
            assert_eq!(digest_and_nodes(serial), digest_and_nodes(parallel));
        }
    }
}
