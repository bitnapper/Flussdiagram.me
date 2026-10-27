import argparse
from collections import Counter
from contextlib import nullcontext
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
import json
import os
from pathlib import Path
import re
import sys
import threading
from tempfile import TemporaryDirectory
import time

from shapely import box as boxes
from shapely.geometry import box
from shapely.strtree import STRtree

try:
    import resource
except ImportError:  # Windows has no resource module.
    resource = None

from . import __version__
from .worker_session import RustWorkerSession, native_pipeline_session
from .native_regional import native_regional_session
from .build_metrics import write_build_metrics
from .build_deferrals import BuildDeferrals, DEFERRALS
from .build_cache import DatasetFingerprints, generator_digest, reusable, save_state, STATE_FILE, backend_fingerprint
from .backend_selection import validate_backend, validate_model_backend, model_adapter_backend
from .areas import AreaIndex
from .catalogue import (
    CATALOGUE_WATERWAYS,
    build_catalogue,
    catalogue_for_publication,
    filter_catalogue,
    parse_region_bbox,
    write_catalogue,
)
from .catalogue_tiles import write_web_catalogue
from .connected_waterbodies import publish_connected_waterbodies, _publish_prepared_waterbodies
from .graph import determine_main_way_ids, inferred_main_way_ids, is_flowing_waterway
from .manifest import manifest_entry, write_manifest
from .river_identity import relation_river_id, way_only_components
from .structure_relations import is_waterway_relation, structure_event_kind
from .osm import OsmDataset
from .pbf import BOUNDARY_FILTER_EXPRESSIONS, REGIONAL_FILTER_EXPRESSIONS, load_pbf_dataset
from .pipeline import process, transfer_hint_relation_ids
from .qa import collect_structural_qa_findings
from .resources import default_web_dir
from .svg_renderer import (
    DEFAULT_LAYOUT_PRESET,
    DEFAULT_VERTICAL_SCALE,
    SVG_LAYOUT_PRESETS,
    VERTICAL_SCALE_MODES,
    render_svg,
)
from .web_assets import DEFAULT_SITE_URL, prepare_web_site


REGIONAL_REPORT_SCHEMA_VERSION = 2
BUILD_METRICS_SCHEMA_VERSION = 1
NETWORK_HOPS = 3
SAFE_WIKIDATA_ID = re.compile(r"^Q[0-9A-Za-z_-]+$")
AUTO_JOBS_MAX = 4
AUTO_WORKER_MEMORY_MIB = 512
AUTO_MEMORY_RESERVE_MIB = 1024


def _format_duration(seconds):
    """Format measured seconds compactly without losing short build times."""
    if seconds < 60:
        return f"{seconds:.3f} s"
    minutes, remaining = divmod(seconds, 60)
    if minutes < 60:
        return f"{int(minutes)} min {remaining:.1f} s"
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours} h {minutes} min {remaining:.1f} s"


class _QuietStatus:
    """Keep an interactive build visibly alive without emitting one line per river."""

    def __init__(self, stream=None):
        self.stream = stream if stream is not None else sys.stderr
        self.done = threading.Event()
        self.worker = None
        self.started = None
        self.phase = None

    def start(self):
        self.started = time.monotonic()
        if self.stream.isatty():
            self.worker = threading.Thread(target=self._animate, daemon=True)
            self.worker.start()

    def set_phase(self, message):
        self.phase = message

    def _animate(self):
        frames = "|/-\\"
        index = 0
        while not self.done.is_set():
            elapsed = _format_duration(time.monotonic() - self.started)
            phase = f" · {self.phase}" if self.phase else ""
            self.stream.write(f"\rBuild läuft {frames[index % len(frames)]} {elapsed}{phase}\033[K")
            self.stream.flush()
            index += 1
            self.done.wait(0.2)

    def stop(self):
        self.done.set()
        if self.worker is not None:
            self.worker.join()
            self.stream.write("\r\033[K")
            self.stream.flush()
            self.worker = None


def _slowest_phase(stage_times, pbf_load_seconds=None):
    names = {"pbf_load_seconds": "PBF laden", "catalogue_seconds": "Katalog erfassen",
             "structural_qa_seconds": "Strukturelle QA", "index_seconds": "Nachbarschaftsindex",
             "rivers_seconds": "Gewässer prüfen und bauen", "areas_seconds": "Bereichsmetadaten",
             "native_area_preparation_seconds": "Gebietsindex vorbereiten",
             "finalization_seconds": "Website und Katalog ausgeben", "catchments_seconds": "Einzugsgebiete"}
    measured = {**stage_times, "pbf_load_seconds": pbf_load_seconds}
    phases = [(key, value) for key, value in measured.items() if key in names and isinstance(value, (int, float)) and value >= 0]
    if not phases:
        return None
    key, seconds = max(phases, key=lambda item: (item[1], item[0]))
    return {"key": key, "name": names[key], "seconds": round(seconds, 3)}


def _slowest_rivers(river_times, limit=5):
    """Return stable, compact summaries of the slowest river builds."""
    ordered = sorted(
        river_times,
        key=lambda item: (-item["seconds"], item["wikidata_id"]),
    )
    return [
        {
            "wikidata_id": item["wikidata_id"],
            "name": item["name"],
            "status": item["status"],
            "seconds": item["seconds"],
        }
        for item in ordered[:limit]
    ]


def _available_memory_mib(meminfo_path=Path("/proc/meminfo"),
                          cgroup_root=Path("/sys/fs/cgroup")):
    """Best-effort available physical memory without another dependency."""
    candidates = []
    try:
        values = {}
        for line in meminfo_path.read_text(encoding="ascii").splitlines():
            key, separator, value = line.partition(":")
            if separator:
                values[key] = int(value.strip().split()[0]) / 1024
        if "MemAvailable" in values:
            candidates.append(values["MemAvailable"])
    except (OSError, ValueError, IndexError):
        pass

    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        if not candidates and pages > 0 and page_size > 0:
            candidates.append(pages * page_size / (1024 * 1024))
    except (AttributeError, OSError, ValueError):
        pass

    for limit_path, usage_path in (
        (cgroup_root / "memory.max", cgroup_root / "memory.current"),
        (cgroup_root / "memory" / "memory.limit_in_bytes",
         cgroup_root / "memory" / "memory.usage_in_bytes"),
    ):
        try:
            limit_text = limit_path.read_text(encoding="ascii").strip()
            if limit_text == "max":
                continue
            limit = int(limit_text)
            usage = int(usage_path.read_text(encoding="ascii").strip())
            # Some cgroup-v1 hosts expose an enormous sentinel for no limit.
            if 0 < limit < 1 << 60:
                candidates.append(max(0, limit - usage) / (1024 * 1024))
                break
        except (OSError, ValueError):
            continue
    return round(min(candidates), 2) if candidates else None


def _parse_jobs(value):
    if value == "auto":
        return value
    try:
        jobs = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(
            "jobs muss 'auto' oder mindestens 1 sein"
        ) from exc
    if jobs < 1:
        raise argparse.ArgumentTypeError(
            "jobs muss 'auto' oder mindestens 1 sein"
        )
    return jobs


def _resolve_jobs(jobs, task_count, available_memory_mib=None,
                  worker_memory_mib=AUTO_WORKER_MEMORY_MIB):
    """Resolve a bounded worker count and expose every limiting factor."""
    if jobs != "auto":
        if not isinstance(jobs, int) or jobs < 1:
            raise ValueError("jobs muss 'auto' oder mindestens 1 sein")
        return min(jobs, max(1, task_count)), {
            "mode": "explicit",
            "requested": jobs,
        }
    if worker_memory_mib < 1:
        raise ValueError("worker_memory_mib muss mindestens 1 sein")

    cpu_count = os.cpu_count()
    cpu_limit = max(1, (cpu_count or 1) - 1)
    memory_limit = None
    if available_memory_mib is not None:
        usable = max(0, available_memory_mib - AUTO_MEMORY_RESERVE_MIB)
        memory_limit = max(1, int(usable // worker_memory_mib))
    limits = [AUTO_JOBS_MAX, cpu_limit, max(1, task_count)]
    if memory_limit is not None:
        limits.append(memory_limit)
    return min(limits), {
        "mode": "auto",
        "cpu_count": cpu_count,
        "cpu_limit": cpu_limit,
        "task_limit": max(1, task_count),
        "hard_limit": AUTO_JOBS_MAX,
        "available_memory_mib": available_memory_mib,
        "memory_reserve_mib": AUTO_MEMORY_RESERVE_MIB,
        "worker_memory_mib": worker_memory_mib,
        "memory_limit": memory_limit,
    }


def _peak_rss_mib():
    """Process peak resident memory in MiB, when the platform exposes it."""
    if resource is None:
        return None
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KiB; FreeBSD and macOS report bytes.
    unit = 1024 if sys.platform.startswith("linux") else 1024 * 1024
    return round(raw / unit, 2)


def _missing_main_edges_details(dataset, river_id):
    """Explain why the selected main Ways could not produce graph edges."""
    main_ids = determine_main_way_ids(dataset, river_id)
    inferred_ids = inferred_main_way_ids(dataset, river_id)
    way_details = []
    totals = Counter()
    for way_id in sorted(main_ids):
        way = dataset.ways.get(way_id)
        if way is None:
            totals["missing_ways"] += 1
            continue
        missing_nodes = sum(node_id not in dataset.nodes for node_id in way.node_ids)
        supported = is_flowing_waterway(way.tags, is_main=True) or way_id in inferred_ids
        usable_edges = sum(
            first != second and first in dataset.nodes and second in dataset.nodes
            for first, second in zip(way.node_ids, way.node_ids[1:])
        ) if supported else 0
        totals["missing_nodes"] += missing_nodes
        totals["usable_edges"] += usable_edges
        if not supported:
            totals["unsupported_ways"] += 1
        if len(way_details) < 20:
            way_details.append({
                "osm_way_id": way_id,
                "waterway": way.tags.get("waterway"),
                "node_count": len(way.node_ids),
                "missing_node_count": missing_nodes,
                "usable_edge_count": usable_edges,
            })
    relations = []
    for relation in sorted(dataset.relations.values(), key=lambda item: item.osm_id):
        if relation_river_id(relation) != river_id or not is_waterway_relation(relation):
            continue
        roles = Counter(
            f"{member.get('type')}:{member.get('role') or '<leer>'}"
            for member in relation.members
        )
        relations.append({"osm_relation_id": relation.osm_id,
                          "waterway": relation.tags.get("waterway"),
                          "member_roles": dict(sorted(roles.items()))})
    return {
        "selected_main_way_count": len(main_ids),
        "missing_way_count": totals["missing_ways"],
        "unsupported_way_count": totals["unsupported_ways"],
        "missing_node_count": totals["missing_nodes"],
        "usable_edge_count": totals["usable_edges"],
        "main_ways_sample": way_details,
        "relations": relations,
    }


@native_pipeline_session
def _render_river_case(wikidata_id, river_dataset, case_dir, layout_preset,
                       vertical_scale, stylesheet_path, way_river_ids=None,
                       standalone_svg=False, *, model_backend="python", rust_command=None,
                       native_dataset_key=None, native_model_key=None, prepared_qa=None, prepared_geojson=None, prepared_metadata=None, compact_native_publication=False):
    """Render one isolated river; return messages for ordered parent output."""
    started = time.perf_counter()
    messages = []
    phase_seconds = {}
    case_dir = Path(case_dir)
    case_dir.mkdir(parents=True, exist_ok=True)
    try:
        model = process(
            wikidata_id, river_dataset, case_dir / "river.json",
            case_dir / f"{wikidata_id}.svg", progress=messages.append,
            layout_preset=layout_preset, vertical_scale=vertical_scale,
            stylesheet_path=stylesheet_path, embedded=True,
            waterway_link_mode="host",
            geojson_path=case_dir / f"{wikidata_id}.geojson",
            phase_timings=phase_seconds,
            way_river_ids=way_river_ids,
            **({} if native_dataset_key is None else {"native_dataset_key": native_dataset_key}),
            **({} if native_model_key is None else {"native_model_key": native_model_key}),
            **({} if prepared_qa is None else {"prepared_qa": prepared_qa}),
            **({} if prepared_geojson is None else {"prepared_geojson": prepared_geojson}),
            **({} if prepared_metadata is None else {"prepared_metadata": prepared_metadata}),
            **({"compact_native_publication":True} if compact_native_publication else {}),
            **({} if model_backend == "python" else
               {"model_backend": model_backend, "rust_command": rust_command}),
        )
        (case_dir / f"{wikidata_id}-embedded.svg").unlink(missing_ok=True)
        if standalone_svg:
            standalone_started = time.perf_counter()
            from .native_publication import NativePublicationView
            render_svg(
                model, case_dir / f"{wikidata_id}-standalone.svg",
                layout_preset=layout_preset, vertical_scale=vertical_scale,
                stylesheet_path=stylesheet_path, waterway_link_mode="standalone",
                **({'native_publication':True} if isinstance(model, NativePublicationView) else {}),
                **({} if model_backend == "python" else {"backend": model_adapter_backend(model_backend), "rust_command": rust_command}),
                **({"retained_model_key": native_model_key} if native_model_key is not None else {}),
            )
            phase_seconds["standalone_svg_seconds"] = round(
                time.perf_counter() - standalone_started, 3
            )
        else:
            (case_dir / f"{wikidata_id}-standalone.svg").unlink(missing_ok=True)
        result = {"wikidata_id": wikidata_id, "name": model.name, "status": "ok"}
    except Exception as exc:
        messages.append(f"  Fehler: {exc}")
        result = {"wikidata_id": wikidata_id, "name": wikidata_id,
                  "status": "error", "error_type": type(exc).__name__,
                  "message": str(exc)}
        if isinstance(exc, ValueError) and str(exc) == "No main-river edges were found":
            result["diagnostics"] = _missing_main_edges_details(
                river_dataset, wikidata_id,
            )
    return (result, messages, round(time.perf_counter() - started, 3),
            _peak_rss_mib(), phase_seconds)


_native_job_worker = None


def _initialize_native_job_worker(worker_argv, cache_limit_bytes):
    """Initialize ownership in the spawned child; start Rust lazily on first job."""
    from multiprocessing.util import Finalize
    from .native_job_worker import NativeJobWorker
    global _native_job_worker
    _native_job_worker = NativeJobWorker(worker_argv, cache_limit_bytes)
    Finalize(None, _native_job_worker.close, exitpriority=20)


def _render_native_subset(session, *args, subset_file, **kwargs):
    started = time.perf_counter()
    session.import_subset_file('river', subset_file)
    imported = time.perf_counter() - started
    result, messages, seconds, peak, phases = _render_river_case(
        *args, model_backend="native", rust_command=session, native_dataset_key='river', **kwargs)
    phases['native_subset_import_seconds'] = round(imported, 3)
    return result, messages, round(seconds + imported, 3), peak, phases


def _render_native_regional_case(*args, worker_argv, cache_limit_bytes, subset_file, **kwargs):
    """Reuse the spawned process's worker; standalone calls own a fresh session."""
    owner = _native_job_worker
    if owner is None:
        with RustWorkerSession(worker_argv, cache_limit_bytes=cache_limit_bytes) as session:
            return _render_native_subset(session, *args, subset_file=subset_file, **kwargs)
    if owner.argv != list(worker_argv) or owner.cache_limit_bytes != cache_limit_bytes:
        raise ValueError('native job worker configuration differs from its pool')
    started = time.perf_counter()
    with owner.job() as (session, info):
        payload = _render_native_subset(session, *args, subset_file=subset_file, **kwargs)
        if payload[0]['status'] == 'error':
            owner.close()
    result, messages, seconds, peak, phases = payload
    result['_native_worker'] = info
    return result, messages, round(time.perf_counter() - started, 3), peak, phases


def _bbox_for_way(dataset, way):
    nodes = [
        dataset.nodes[node_id]
        for node_id in way.node_ids
        if node_id in dataset.nodes
    ]
    if not nodes:
        return None
    return (
        min(node.lon for node in nodes),
        min(node.lat for node in nodes),
        max(node.lon for node in nodes),
        max(node.lat for node in nodes),
    )


def _bbox_intersects(left, right):
    return not (
        left[2] < right[0]
        or left[0] > right[2]
        or left[3] < right[1]
        or left[1] > right[3]
    )


def _is_water_area(tags):
    return tags.get("natural") == "water" or bool(tags.get("water"))


def _is_waterway_relation(relation):
    return is_waterway_relation(relation)


def _is_linear_feature(tags):
    return (
        bool(tags.get("waterway"))
        or tags.get("barrier") in {"weir", "dam"}
        or tags.get("natural") in {"water", "coastline"}
        or bool(tags.get("water"))
    )


class BoundingBoxIndex:
    """Find inclusive bounding-box overlaps without scanning the region."""

    def __init__(self, bboxes):
        self.bboxes = bboxes
        self.ids = list(bboxes)
        self.tree = STRtree([box(*bboxes[ident]) for ident in self.ids]) if self.ids else None

    def intersecting(self, bounds):
        if self.tree is None:
            return set()
        # STRtree.query without a predicate already returns inclusive envelope
        # overlaps. The indexed geometries are the bounding boxes themselves,
        # so repeating the same coordinate comparisons in Python adds no test.
        positions = self.tree.query(box(*bounds)).tolist()
        return set(map(self.ids.__getitem__, positions))

    def intersecting_many(self, bounds_list):
        """Query bounded batches; retain the exact inclusive overlap check."""
        if self.tree is None:
            return set()
        bounds_list = list(dict.fromkeys(bounds_list))
        result = set()
        for offset in range(0, len(bounds_list), 256):
            chunk = bounds_list[offset:offset + 256]
            geometries = boxes(*zip(*chunk))
            queries, candidates = self.tree.query(geometries)
            result.update(
                self.ids[int(candidate)]
                for query, candidate in zip(queries, candidates)
                if _bbox_intersects(chunk[int(query)], self.bboxes[self.ids[int(candidate)]])
            )
        return result


class RegionalDatasetIndex:
    """Create small per-river datasets from one regional OSM dataset."""

    def __init__(self, dataset):
        self.dataset = dataset
        self.transfer_relation_ids = set(transfer_hint_relation_ids(dataset, dataset.relations))
        self.node_to_way_ids = {}
        self.way_to_relation_ids = {}
        self.direct_way_ids_by_qid = {}
        self.way_river_ids = {}
        self.relation_ids_by_qid = {}
        self.included_relation_way_ids_by_qid = {}
        self.excluded_relation_way_ids_by_qid = {}
        for river_id, way_ids in way_only_components(dataset, CATALOGUE_WATERWAYS).items():
            self.direct_way_ids_by_qid[river_id] = set(way_ids)
            self.way_river_ids.update({way_id: river_id for way_id in way_ids})
        for way in dataset.ways.values():
            wikidata_id = way.tags.get("wikidata")
            if wikidata_id:
                self.direct_way_ids_by_qid.setdefault(wikidata_id, set()).add(
                    way.osm_id
                )
            for node_id in way.node_ids:
                self.node_to_way_ids.setdefault(node_id, set()).add(way.osm_id)
        for relation in dataset.relations.values():
            wikidata_id = relation.tags.get("wikidata") or (
                f"R{relation.osm_id}" if _is_waterway_relation(relation) else None
            )
            if wikidata_id:
                self.relation_ids_by_qid.setdefault(wikidata_id, set()).add(
                    relation.osm_id
                )
            for member in relation.members:
                if member.get("type") != "way" or member.get("ref") is None:
                    continue
                way_id = int(member["ref"])
                self.way_to_relation_ids.setdefault(way_id, set()).add(
                    relation.osm_id
                )
                if wikidata_id and _is_waterway_relation(relation):
                    role = member.get("role") or ""
                    destination = (
                        self.excluded_relation_way_ids_by_qid
                        if role in {"side_stream", "anabranch", "tributary"}
                        else self.included_relation_way_ids_by_qid
                    )
                    destination.setdefault(wikidata_id, set()).add(way_id)

        self.water_area_way_bboxes = {}
        self.bridge_way_bboxes = {}
        for way in dataset.ways.values():
            if way.tags.get("bridge") and way.tags.get("bridge") != "no":
                bbox = _bbox_for_way(dataset, way)
                if bbox is not None:
                    self.bridge_way_bboxes[way.osm_id] = bbox
            if (
                len(way.node_ids) >= 4
                and way.node_ids[0] == way.node_ids[-1]
                and _is_water_area(way.tags)
            ):
                bbox = _bbox_for_way(dataset, way)
                if bbox is not None:
                    self.water_area_way_bboxes[way.osm_id] = bbox

        self.water_area_relation_bboxes = {}
        self.structure_relation_bboxes = {}
        for relation in dataset.relations.values():
            if structure_event_kind(relation.tags):
                member_bboxes = [
                    _bbox_for_way(dataset, dataset.ways[int(member["ref"])])
                    for member in relation.members
                    if member.get("type") == "way"
                    and member.get("ref") is not None
                    and int(member["ref"]) in dataset.ways
                ]
                member_bboxes = [bbox for bbox in member_bboxes if bbox is not None]
                if member_bboxes:
                    self.structure_relation_bboxes[relation.osm_id] = (
                        min(bbox[0] for bbox in member_bboxes),
                        min(bbox[1] for bbox in member_bboxes),
                        max(bbox[2] for bbox in member_bboxes),
                        max(bbox[3] for bbox in member_bboxes),
                    )
            if relation.tags.get("type") != "multipolygon" or not _is_water_area(
                relation.tags
            ):
                continue
            member_bboxes = [
                _bbox_for_way(dataset, dataset.ways[int(member["ref"])])
                for member in relation.members
                if member.get("type") == "way"
                and member.get("ref") is not None
                and int(member["ref"]) in dataset.ways
            ]
            member_bboxes = [bbox for bbox in member_bboxes if bbox is not None]
            if member_bboxes:
                self.water_area_relation_bboxes[relation.osm_id] = (
                    min(bbox[0] for bbox in member_bboxes),
                    min(bbox[1] for bbox in member_bboxes),
                    max(bbox[2] for bbox in member_bboxes),
                    max(bbox[3] for bbox in member_bboxes),
                )

        self.water_area_way_index = BoundingBoxIndex(self.water_area_way_bboxes)
        self.bridge_way_index = BoundingBoxIndex(self.bridge_way_bboxes)
        self.water_area_relation_index = BoundingBoxIndex(self.water_area_relation_bboxes)
        self.structure_relation_index = BoundingBoxIndex(self.structure_relation_bboxes)

    def _ways_at_nodes(self, node_ids):
        return {
            way_id
            for node_id in node_ids
            for way_id in self.node_to_way_ids.get(node_id, ())
        }

    def _main_way_ids(self, wikidata_id):
        direct_ids = self.direct_way_ids_by_qid.get(wikidata_id, set())
        included_ids = self.included_relation_way_ids_by_qid.get(
            wikidata_id, set()
        )
        excluded_ids = self.excluded_relation_way_ids_by_qid.get(
            wikidata_id, set()
        )
        return (direct_ids - excluded_ids) | included_ids

    def _add_relation_members(self, relation_id, way_ids, relation_ids, seen=None):
        seen = set(seen or ())
        if relation_id in seen or relation_id not in self.dataset.relations:
            return
        seen.add(relation_id)
        relation_ids.add(relation_id)
        for member in self.dataset.relations[relation_id].members:
            member_id = member.get("ref")
            if member_id is None:
                continue
            member_id = int(member_id)
            if member.get("type") == "way":
                way_ids.add(member_id)
            elif member.get("type") == "relation":
                self._add_relation_members(
                    member_id, way_ids, relation_ids, seen
                )

    def subset_for(self, wikidata_id, timings=None):
        started = time.perf_counter()

        def measure(name):
            nonlocal started
            now = time.perf_counter()
            if timings is not None:
                timings[name] = round(now - started, 6)
            started = now

        main_way_ids = self._main_way_ids(wikidata_id)
        selected_way_ids = set(main_way_ids)
        selected_relation_ids = set(
            self.relation_ids_by_qid.get(wikidata_id, ())
        )
        main_node_ids = {
            node_id
            for way_id in main_way_ids
            if way_id in self.dataset.ways
            for node_id in self.dataset.ways[way_id].node_ids
        }

        measure("main_members_seconds")
        frontier_nodes = set(main_node_ids)
        expanded_way_ids = set()
        for _ in range(NETWORK_HOPS):
            candidates = self._ways_at_nodes(frontier_nodes)
            waterway_ids = {
                way_id
                for way_id in candidates
                if way_id in self.dataset.ways
                and self.dataset.ways[way_id].tags.get("waterway")
            }
            selected_way_ids.update(waterway_ids)
            new_way_ids = waterway_ids - expanded_way_ids
            expanded_way_ids.update(new_way_ids)
            frontier_nodes = {
                node_id
                for way_id in new_way_ids
                for node_id in self.dataset.ways[way_id].node_ids
            }

        selected_way_ids.update(
            way_id
            for way_id in self._ways_at_nodes(main_node_ids)
            if way_id in self.dataset.ways
            and _is_linear_feature(self.dataset.ways[way_id].tags)
        )

        measure("neighborhood_seconds")
        spatial_started = time.perf_counter()
        spatial_times = {}

        def spatial_measure(name):
            nonlocal spatial_started
            now = time.perf_counter()
            spatial_times[name] = round(now - spatial_started, 6)
            spatial_started = now

        main_bbox = None
        main_nodes = [
            self.dataset.nodes[node_id]
            for node_id in main_node_ids
            if node_id in self.dataset.nodes
        ]
        if main_nodes:
            main_way_bboxes = [
                _bbox_for_way(self.dataset, self.dataset.ways[way_id])
                for way_id in main_way_ids
                if way_id in self.dataset.ways
            ]
            main_way_bboxes = [
                bbox for bbox in main_way_bboxes if bbox is not None
            ]
            main_bbox = (
                min(node.lon for node in main_nodes),
                min(node.lat for node in main_nodes),
                max(node.lon for node in main_nodes),
                max(node.lat for node in main_nodes),
            )
            spatial_measure("bounds_seconds")
            selected_way_ids.update(self.water_area_way_index.intersecting(main_bbox))
            spatial_measure("water_area_ways_seconds")
            # Keep the same per-main-way bounding boxes used by the old scan.
            # Precise bridge intersections are still checked by find_crossings().
            selected_way_ids.update(self.bridge_way_index.intersecting_many(main_way_bboxes))
            spatial_measure("bridges_seconds")
            for relation_id in sorted(self.water_area_relation_index.intersecting(main_bbox)):
                self._add_relation_members(
                    relation_id, selected_way_ids, selected_relation_ids
                )
            spatial_measure("water_area_relations_seconds")
            structure_ids = self.structure_relation_index.intersecting_many(main_way_bboxes)
            for relation_id in sorted(structure_ids):
                self._add_relation_members(
                    relation_id, selected_way_ids, selected_relation_ids
                )

            spatial_measure("structure_relations_seconds")

        if timings is not None:
            timings["spatial_query_stages_seconds"] = spatial_times
        measure("spatial_candidates_seconds")
        for way_id in tuple(selected_way_ids):
            for relation_id in self.way_to_relation_ids.get(way_id, ()):
                relation = self.dataset.relations[relation_id]
                if _is_waterway_relation(relation):
                    selected_relation_ids.add(relation_id)

        outlet_way_ids = set()
        touching_way_ids = set()
        for way_id in selected_way_ids.difference(main_way_ids):
            way = self.dataset.ways.get(way_id)
            if way is None or not is_flowing_waterway(way.tags):
                continue
            if set(way.node_ids).intersection(main_node_ids):
                touching_way_ids.add(way_id)
            if any(
                left in main_node_ids and right not in main_node_ids
                for left, right in zip(way.node_ids, way.node_ids[1:])
            ):
                outlet_way_ids.add(way_id)
        outlet_relation_ids = {
            relation_id
            for way_id in outlet_way_ids
            for relation_id in self.way_to_relation_ids.get(way_id, ())
            if _is_waterway_relation(self.dataset.relations[relation_id])
        }
        touching_relation_ids = {
            relation_id
            for way_id in touching_way_ids
            for relation_id in self.way_to_relation_ids.get(way_id, ())
            if _is_waterway_relation(self.dataset.relations[relation_id])
        }
        transfer_relation_ids = touching_relation_ids & self.transfer_relation_ids
        for relation_id in outlet_relation_ids | transfer_relation_ids:
            self._add_relation_members(
                relation_id, selected_way_ids, selected_relation_ids
            )

        # Transfer geometry may end far beyond NETWORK_HOPS. Keep only the
        # waterway Ways touching a hinted relation and their relation bodies;
        # do not expand the foreign river or its tributary system recursively.
        transfer_member_way_ids = {
            int(member["ref"])
            for relation_id in transfer_relation_ids
            for member in self.dataset.relations[relation_id].members
            if member.get("type") == "way" and member.get("ref") is not None
        }
        transfer_node_ids = {
            node_id
            for way_id in transfer_member_way_ids
            if way_id in self.dataset.ways
            for node_id in self.dataset.ways[way_id].node_ids
        }
        transfer_neighbor_way_ids = {
            way_id
            for way_id in self._ways_at_nodes(transfer_node_ids)
            if way_id in self.dataset.ways
            and self.dataset.ways[way_id].tags.get("waterway")
        }
        selected_way_ids.update(transfer_neighbor_way_ids)
        selected_relation_ids.update(
            relation_id
            for way_id in transfer_neighbor_way_ids
            for relation_id in self.way_to_relation_ids.get(way_id, ())
            if _is_waterway_relation(self.dataset.relations[relation_id])
        )

        measure("connected_relations_seconds")
        boundary_way_ids = {
            way_id
            for way_id in selected_way_ids
            if way_id in self.water_area_way_bboxes
        }
        boundary_way_ids.update(
            int(member["ref"])
            for relation_id in selected_relation_ids
            if relation_id in self.water_area_relation_bboxes
            for member in self.dataset.relations[relation_id].members
            if member.get("type") == "way" and member.get("ref") is not None
        )
        boundary_node_ids = {
            node_id
            for way_id in boundary_way_ids
            if way_id in self.dataset.ways
            for node_id in self.dataset.ways[way_id].node_ids
        }
        selected_way_ids.update(
            way_id
            for way_id in self._ways_at_nodes(boundary_node_ids)
            if way_id in self.dataset.ways
            and (
                self.dataset.ways[way_id].tags.get("waterway") in {"weir", "dam"}
                or self.dataset.ways[way_id].tags.get("barrier") in {"weir", "dam"}
            )
        )

        measure("boundary_structures_seconds")
        subset = OsmDataset()
        subset.ways = {
            way_id: self.dataset.ways[way_id]
            for way_id in selected_way_ids
            if way_id in self.dataset.ways
        }
        node_ids = {
            node_id for way in subset.ways.values() for node_id in way.node_ids
        }
        node_ids.update(
            int(member["ref"])
            for relation_id in selected_relation_ids
            if relation_id in self.dataset.relations
            for member in self.dataset.relations[relation_id].members
            if member.get("type") == "node" and member.get("ref") is not None
        )
        subset.nodes = {
            node_id: self.dataset.nodes[node_id]
            for node_id in node_ids
            if node_id in self.dataset.nodes
        }
        subset.relations = {
            relation_id: self.dataset.relations[relation_id]
            for relation_id in selected_relation_ids
            if relation_id in self.dataset.relations
        }
        measure("materialization_seconds")
        return subset


@native_regional_session
def build_regional_site(
    dataset,
    output_dir,
    web_dir,
    wikidata_ids=None,
    source_names=(),
    progress=None,
    layout_preset=DEFAULT_LAYOUT_PRESET,
    vertical_scale=DEFAULT_VERTICAL_SCALE,
    stylesheet_path=None,
    region_bbox=None,
    pbf_load_seconds=None,
    jobs=1,
    boundary_dataset=None,
    available_memory_mib=None,
    worker_memory_mib=AUTO_WORKER_MEMORY_MIB,
    site_url=DEFAULT_SITE_URL,
    resume=False,
    incremental=False,
    standalone_svg=False,
    catchments=None,
    catchment_cache=None,
    refresh_catchments=False,
    catchment_jobs=None,
    areas_backend=None,
    rust_command=None,
    structural_qa_backend="python",
    manifest_backend="python",
    model_backend="python",
    tiles_backend=None,
    connected_waterbodies_backend=None,
    regional_backend="python",
    native_cache_mib=2048,
    native_worker_reuse=False,
    native_model_batch_size=0,
    native_model_workers=1,
    native_region_pbf_paths=None,
    native_area_pbf_paths=None,
    osmium_command="osmium",
    _native_region=None,
    _native_area_index=None,
):
    validate_model_backend(model_backend, rust_command)
    if areas_backend is None:
        areas_backend = "rust" if model_backend == "native" else "python"
    if areas_backend not in {"python", "rust", "compare"}:
        raise ValueError("unknown area backend")
    if areas_backend != "python" and not rust_command:
        raise ValueError("Rust area backend requires --rust-command")
    if type(native_worker_reuse) is not bool or (native_worker_reuse and regional_backend != "native"):
        raise ValueError("native_worker_reuse requires a boolean and --regional-backend native")
    if (type(native_model_batch_size) is not int or not 0 <= native_model_batch_size <= 1024
            or (native_model_batch_size and (regional_backend != "native" or jobs != 1))):
        raise ValueError("native_model_batch_size requires 0..1024, --regional-backend native and --jobs 1 when enabled")
    if (type(native_model_workers) is not int or not 1 <= native_model_workers <= 32
            or (native_model_workers > 1 and not native_model_batch_size)):
        raise ValueError("native_model_workers requires 1..32 and an enabled native model batch")
    tiles_backend = model_adapter_backend(model_backend) if tiles_backend is None else tiles_backend
    connected_waterbodies_backend = model_adapter_backend(model_backend) if connected_waterbodies_backend is None else connected_waterbodies_backend
    backend_context = backend_fingerprint({"model": model_backend, "areas": areas_backend,
                                          "structural_qa": structural_qa_backend,
                                          "manifest": manifest_backend, "tiles": tiles_backend,
                                          "object_index": model_adapter_backend(model_backend),
                                          "sitemap": model_adapter_backend(model_backend),
                                          "seo_html": model_adapter_backend(model_backend),
                                          "connected_waterbodies": connected_waterbodies_backend}, rust_command)
    backend_context["components"]["regional"] = regional_backend
    if resume and any(value != "python" for value in backend_context["components"].values()):
        raise ValueError("--resume cannot validate native backends; use --incremental")
    if native_area_pbf_paths is not None and (areas_backend != "rust" or not isinstance(rust_command, RustWorkerSession)):
        raise ValueError("Native area PBF paths require Rust areas and a worker session")
    has_boundaries = boundary_dataset is not None or native_area_pbf_paths is not None
    progress = progress or (lambda _message: None)
    if catchment_jobs is not None and (not isinstance(catchment_jobs, int) or not 1 <= catchment_jobs <= 32):
        raise ValueError("Catchment jobs must be between 1 and 32")
    if resume and incremental:
        raise ValueError("--resume und --incremental schließen sich gegenseitig aus")
    build_started = _native_region.started if _native_region is not None else time.perf_counter()
    stage_times = {}
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    catalogue_started = time.perf_counter()
    source_catalogue = (_native_region.catalogue if _native_region is not None
                        and _native_region.catalogue is not None else build_catalogue(dataset))
    initial_catalogue = filter_catalogue(source_catalogue, region_bbox)
    stage_times["catalogue_seconds"] = round(time.perf_counter() - catalogue_started, 3)
    stage_started = time.perf_counter()
    names = {
        (feature["properties"].get("river_id") or feature["properties"]["wikidata_id"]): feature["properties"].get("name")
        for feature in initial_catalogue["features"]
    }
    available_ids = sorted(names)
    requested_ids = sorted(set(wikidata_ids or available_ids))
    if jobs == "auto" and available_memory_mib is None:
        available_memory_mib = _available_memory_mib()
    effective_jobs, job_limits = _resolve_jobs(
        jobs,
        len(requested_ids),
        available_memory_mib,
        worker_memory_mib,
    )
    if jobs == "auto":
        memory = (
            f", {available_memory_mib:.0f} MiB verfügbar"
            if available_memory_mib is not None else ", RAM unbekannt"
        )
        progress(f"Parallelität: auto -> {effective_jobs} Prozesse{memory}")
    qa_ids = set(available_ids) | set(requested_ids)
    if _native_region is not None:
        structural_findings = _native_region.structural_findings(qa_ids, structural_qa_backend)
    else:
        structural_findings = collect_structural_qa_findings(
            dataset, qa_ids,
            **({} if structural_qa_backend == "python" else
               {"backend": structural_qa_backend, "rust_command": rust_command}),
        )
    finding_codes_by_qid = {}
    for finding in structural_findings:
        finding_codes_by_qid.setdefault(finding.wikidata_id, set()).add(
            finding.code
        )
        progress(
            f"QA-Hinweis [{finding.code}] {finding.wikidata_id}: "
            f"{finding.message}"
        )
    severity_counts = Counter(
        finding.severity for finding in structural_findings
    )
    stage_times["structural_qa_seconds"] = round(time.perf_counter() - stage_started, 3)
    stage_started = time.perf_counter()
    index = _native_region if _native_region is not None else RegionalDatasetIndex(dataset)
    stage_times["index_seconds"] = round(time.perf_counter() - stage_started, 3)
    if _native_region is not None:
        stage_times.update(_native_region.timings)
    if _native_region is not None:
        _native_region.release_python_region()
        if _native_region.python_region_released:
            progress("Native Region: Katalog und QA ohne vollständige Python-Region vorbereitet"
                     if _native_region.native_preparation else
                     "Native Region: temporäre Python-Region nach Katalog und QA freigegeben")
    stage_started = time.perf_counter()
    successful_dirs = []
    results = []
    river_times = []
    reused_count = 0
    signatures = {}
    preparation_stages = {}
    native_model_batches = []
    requested_id_set = set(requested_ids) - DEFERRALS.keys()
    fingerprints = DatasetFingerprints()
    deferrals = BuildDeferrals(output_dir)
    deferred_results = {}
    early_cached = {}
    native_fingerprints = (_native_region is not None and _native_region.native_preparation
                           and _native_region._native_cache_preparation
                           and "compare" not in backend_context["components"].values())
    fingerprint_links = ({wid:identity for wid,identity in index.way_river_ids.items()
                          if identity in requested_id_set} if native_fingerprints else {})
    from .regional_model_batch import _PREPARE_NATIVE_QA
    compact_publication = bool(native_fingerprints and native_model_batch_size
        and _native_region._compact_publication_records and _PREPARE_NATIVE_QA)
    if _native_region is not None:
        _native_region.compact_publication = compact_publication
    render_options = {"generator": generator_digest(stylesheet_path), "layout": layout_preset,
                      "vertical_scale": vertical_scale, "standalone_svg": standalone_svg,
                      "boundary_metadata": has_boundaries,
                      "backends": backend_context}

    def cached(wikidata_id):
        if wikidata_id in early_cached:
            return early_cached[wikidata_id]
        if wikidata_id in deferred_results:
            result = deferred_results[wikidata_id]
            return result, [result["message"]], 0.0, None, {}
        if "compare" in backend_context["components"].values() or not (resume or incremental):
            return None
        case_dir = output_dir / "rivers" / wikidata_id
        if resume:
            try:
                state = json.loads((case_dir / STATE_FILE).read_text())
                previous = state.get("backends", {}).get("components", {})
                if any(value != "python" for value in previous.values()):
                    return None
            except (OSError, ValueError, AttributeError):
                pass
        if incremental and not reusable(case_dir, signatures[wikidata_id], wikidata_id, standalone_svg):
            return None
        # Migrate the previous pair without recalculating the river. Never
        # interpret the old standalone ID.svg as the new embedded web SVG.
        legacy = case_dir / f"{wikidata_id}-embedded.svg"
        web_svg = case_dir / f"{wikidata_id}.svg"
        export = case_dir / f"{wikidata_id}-standalone.svg"
        if legacy.is_file():
            if standalone_svg:
                # Old direct links point to ID.svg and need a fresh export.
                return None
            legacy.replace(web_svg)
        if standalone_svg and not export.is_file():
            return None
        if not standalone_svg and export.is_file():
            export.unlink()
        try:
            entry = manifest_entry(case_dir, output_dir,
                **({} if manifest_backend == "python" else {"backend": manifest_backend, "rust_command": rust_command}))
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if (entry.get("river_id") or entry["wikidata_id"]) != wikidata_id:
            return None
        return (
            {"wikidata_id": wikidata_id, "name": entry["name"],
             "status": "ok", "reused": True},
            [f"  Wiederverwendet: {entry['name']} ({wikidata_id})"],
            0.0, None, {},
        )

    def prepare(wikidata_id):
        if not (SAFE_WIKIDATA_ID.fullmatch(wikidata_id) or
                re.fullmatch(r"[RW][1-9][0-9]*", wikidata_id)):
            raise ValueError("Ungültige Wikidata-ID; kein sicheres Ausgabeverzeichnis")
        stages = preparation_stages[wikidata_id] = {}
        started = time.perf_counter()
        stages["subset_stages_seconds"] = {}
        use_native_fingerprint = native_fingerprints and wikidata_id not in DEFERRALS
        if use_native_fingerprint:
            signatures[wikidata_id] = _native_region.fingerprint(wikidata_id,
                fingerprint_links, render_options, include_selection=not incremental)
            stages["native_fingerprint_seconds"] = round(time.perf_counter() - started, 6)
            payload = cached(wikidata_id)
            if payload is not None:
                early_cached[wikidata_id] = payload
                stages["cache_before_materialization"] = True
                return None, {}
            started = time.perf_counter()
        if compact_publication and use_native_fingerprint:
            selection = index.select_for(wikidata_id, stages["subset_stages_seconds"])
            river_dataset = None
            selected_way_ids = selection["way_ids"]
            stages["publication_records_deferred_to_batch"] = True
        else:
            river_dataset = index.subset_for(wikidata_id, stages["subset_stages_seconds"])
            selected_way_ids = river_dataset.ways
        stages["subset_seconds"] = round(time.perf_counter() - started, 6)
        started = time.perf_counter()
        way_river_ids = {
            way_id: index.way_river_ids[way_id]
            for way_id in selected_way_ids
            if way_id in index.way_river_ids
            and index.way_river_ids[way_id] in requested_id_set
        }
        stages["links_seconds"] = round(time.perf_counter() - started, 6)
        started = time.perf_counter()
        if not use_native_fingerprint:
            signatures[wikidata_id] = fingerprints.signature(river_dataset, way_river_ids, render_options)
        stages["fingerprint_seconds"] = round(time.perf_counter() - started, 6)
        if wikidata_id in DEFERRALS:
            data_fingerprint = fingerprints.signature(river_dataset, {}, {"review_schema": 1})
            deferred_results[wikidata_id] = deferrals.result(
                wikidata_id, names.get(wikidata_id) or wikidata_id, data_fingerprint,
            )
        return river_dataset, way_river_ids

    def failed(wikidata_id, exc):
        message = str(exc)
        return (
            {"wikidata_id": wikidata_id, "name": names.get(wikidata_id) or wikidata_id,
             "status": "error", "error_type": type(exc).__name__, "message": message},
            [f"  Fehler: {message}"], 0.0, None, {},
        )

    def record(wikidata_id, payload, preparation_seconds):
        nonlocal reused_count
        result, messages, render_seconds, worker_peak, phase_seconds = payload
        native_worker = result.pop('_native_worker', None)
        native_batch = result.pop('_native_model_batch', None)
        reused_count += bool(result.get("reused"))
        if result["status"] == "error":
            result["name"] = names.get(wikidata_id) or wikidata_id
        for message in messages:
            if message.startswith("QA-Hinweis ["):
                code = message.partition("[")[2].partition("]")[0]
                if code in finding_codes_by_qid.get(wikidata_id, set()):
                    continue
            progress(message)
        if result["status"] == "ok":
            successful_dirs.append(output_dir / "rivers" / wikidata_id)
        results.append(result)
        preparation_seconds = round(preparation_seconds, 3)
        render_seconds = round(render_seconds, 3)
        river_times.append({
            "wikidata_id": wikidata_id,
            "name": result["name"],
            "status": result["status"],
            "preparation_seconds": preparation_seconds,
            "preparation_phase_seconds": preparation_stages.pop(wikidata_id, {}),
            "render_seconds": render_seconds,
            "seconds": round(preparation_seconds + render_seconds, 3),
            "worker_process_peak_rss_mib": worker_peak,
            "phase_seconds": phase_seconds,
            **({"native_worker": native_worker} if native_worker is not None else {}),
            **({"native_model_batch": native_batch} if native_batch is not None else {}),
            **({"reused": True} if result.get("reused") else {}),
        })

    def report_completion(wikidata_id, payload, preparation_seconds):
        result, _messages, render_seconds, _worker_peak, _phase_seconds = payload
        state = {"ok": "Fertig", "deferred": "Zurückgestellt",
                 "review_required": "Erneut prüfen"}.get(result["status"], "Fehlgeschlagen")
        name = (result.get("name") if result["status"] == "ok"
                else names.get(wikidata_id)) or wikidata_id
        elapsed = round(preparation_seconds + render_seconds, 3)
        progress(
            f"  {state}: {name} ({wikidata_id}) – "
            f"{_format_duration(elapsed)}"
        )

    if native_model_batch_size:
        from .regional_model_batch import render_regional_model_batches
        render_regional_model_batches(
            requested_ids, native_model_batch_size, _native_region, workers=native_model_workers,
            prepare=prepare, cached=cached, failed=failed, record=record,
            report_completion=report_completion, progress=progress, names=names,
            output_dir=output_dir, layout_preset=layout_preset, vertical_scale=vertical_scale,
            stylesheet_path=stylesheet_path, standalone_svg=standalone_svg,
            render_case=_render_river_case, batches=native_model_batches)
    elif effective_jobs == 1:
        for position, wikidata_id in enumerate(requested_ids, start=1):
            progress(f"[{position}/{len(requested_ids)}] "
                     f"{names.get(wikidata_id) or wikidata_id} ({wikidata_id})")
            started = time.perf_counter()
            try:
                river_dataset, way_river_ids = prepare(wikidata_id)
                payload = cached(wikidata_id)
                if payload is None:
                    (output_dir / "rivers" / wikidata_id / STATE_FILE).unlink(missing_ok=True)
                    native_key = None
                    if _native_region is not None:
                        subset_started = time.perf_counter()
                        native_key = _native_region.retain_river(wikidata_id)
                        preparation_stages[wikidata_id]["native_subset_seconds"] = round(time.perf_counter() - subset_started, 6)
                    preparation = time.perf_counter() - started
                    try:
                        payload = _render_river_case(
                            wikidata_id, river_dataset, output_dir / "rivers" / wikidata_id,
                            layout_preset, vertical_scale, stylesheet_path, way_river_ids,
                            standalone_svg,
                            **({} if model_backend == "python" else
                               {"model_backend": model_backend, "rust_command": rust_command}),
                            **({} if native_key is None else {"native_dataset_key": native_key}),
                        )
                    finally:
                        if _native_region is not None:
                            _native_region.release_river()
                else:
                    preparation = time.perf_counter() - started
            except Exception as exc:
                preparation = time.perf_counter() - started
                payload = failed(wikidata_id, exc)
            record(wikidata_id, payload, preparation)
            report_completion(wikidata_id, payload, preparation)
    else:
        # Submit only one compact river subset per worker. The full regional
        # dataset stays in the parent, avoiding one copy per process.
        completed = {}
        pending = {}
        # A native parent already has reader threads and live pipes. Spawn
        # isolates their ownership and avoids copying a caller's Python region.
        pool_options = ({"mp_context": multiprocessing.get_context("spawn")}
                        if _native_region is not None else {})
        if _native_region is not None and native_worker_reuse:
            pool_options.update(initializer=_initialize_native_job_worker,
                                initargs=(list(_native_region.session.argv), native_cache_mib * 1024**2))
        transfer_context = (TemporaryDirectory(prefix='riverfahrplan-subsets-')
                            if _native_region is not None else nullcontext(None))
        with transfer_context as transfer_dir, ProcessPoolExecutor(max_workers=effective_jobs, **pool_options) as pool:
            for position, wikidata_id in enumerate(requested_ids, start=1):
                progress(f"[{position}/{len(requested_ids)}] "
                         f"{names.get(wikidata_id) or wikidata_id} ({wikidata_id})")
                started = time.perf_counter()
                subset_file = None
                try:
                    river_dataset, way_river_ids = prepare(wikidata_id)
                    payload = cached(wikidata_id)
                    if payload is not None:
                        preparation = time.perf_counter() - started
                        report_completion(wikidata_id, payload, preparation)
                        completed[position] = (wikidata_id, payload, preparation)
                    else:
                        (output_dir / "rivers" / wikidata_id / STATE_FILE).unlink(missing_ok=True)
                        if _native_region is not None:
                            transfer_started = time.perf_counter()
                            subset_file = Path(transfer_dir) / f'{wikidata_id}.json'
                            transferred = _native_region.subset_file(wikidata_id, subset_file)
                            preparation_stages[wikidata_id]['native_subset_export_seconds'] = round(time.perf_counter() - transfer_started, 6)
                            preparation_stages[wikidata_id]['native_subset_transfer_bytes'] = transferred['bytes']
                        preparation = time.perf_counter() - started
                        render_case = (_render_native_regional_case if _native_region is not None
                                       else _render_river_case)
                        worker_options = (
                            {"worker_argv": list(_native_region.session.argv),
                             "subset_file": subset_file,
                             "cache_limit_bytes": native_cache_mib * 1024**2}
                            if _native_region is not None else
                            ({} if model_backend == "python" else
                             {"model_backend": model_backend, "rust_command": rust_command}))
                        future = pool.submit(
                            render_case, wikidata_id, river_dataset,
                            output_dir / "rivers" / wikidata_id,
                            layout_preset, vertical_scale, stylesheet_path, way_river_ids,
                            standalone_svg,
                            **worker_options,
                        )
                        pending[future] = (position, wikidata_id, preparation, subset_file)
                except Exception as exc:
                    if subset_file is not None:
                        subset_file.unlink(missing_ok=True)
                    preparation = time.perf_counter() - started
                    payload = failed(wikidata_id, exc)
                    report_completion(wikidata_id, payload, preparation)
                    completed[position] = (wikidata_id, payload, preparation)
                if len(pending) >= effective_jobs:
                    future = next(as_completed(pending))
                    task_position, task_id, preparation, subset_file = pending.pop(future)
                    try:
                        payload = future.result()
                    except Exception as exc:
                        payload = failed(task_id, exc)
                    finally:
                        if subset_file is not None:
                            subset_file.unlink(missing_ok=True)
                    report_completion(task_id, payload, preparation)
                    completed[task_position] = (task_id, payload, preparation)
            for future in as_completed(pending):
                task_position, task_id, preparation, subset_file = pending[future]
                try:
                    payload = future.result()
                except Exception as exc:
                    payload = failed(task_id, exc)
                finally:
                    if subset_file is not None:
                        subset_file.unlink(missing_ok=True)
                report_completion(task_id, payload, preparation)
                completed[task_position] = (task_id, payload, preparation)
        for position in sorted(completed):
            task_id, payload, preparation = completed[position]
            record(task_id, payload, preparation)

    # Hold the immutable, owned PBF source through native area publication so
    # main-path coordinates can be resolved without another Python file view.
    native_area_dataset_key = None
    prepared_waterbodies = None
    if _native_region is not None:
        retained_waterbodies = (_native_region.native_preparation
            and _native_region.python_region_released and connected_waterbodies_backend == 'rust')
        if (_native_region.native_preparation and _native_region.python_region_released
                and _native_area_index is not None and areas_backend == 'rust'
                and model_adapter_backend(model_backend) == 'rust' and has_boundaries):
            native_area_dataset_key = _native_region.key
        provenance_only = retained_waterbodies and (not has_boundaries or native_area_dataset_key is not None)
        if _native_region.python_region_released:
            # Native preparation validates against source tags; only independent
            # area/waterbody adapters need the complete coordinate/topology view.
            river_dataset = None
            publication_started = time.perf_counter()
            dataset = _native_region.publication_dataset(source_catalogue, successful_dirs,
                **({'provenance_only':True} if provenance_only else {}))
            stage_times["publication_records_seconds"] = round(time.perf_counter() - publication_started, 3)
            stage_times["publication_records_counts"] = {
                name: len(getattr(dataset, name)) for name in ("nodes", "ways", "relations")}
        if retained_waterbodies:
            from .connected_waterbodies_rust import prepare as prepare_waterbodies
            preparation_started = time.perf_counter()
            publication_catalogue = catalogue_for_publication(
                source_catalogue, {directory.name for directory in successful_dirs}, region_bbox)
            prepared_waterbodies = prepare_waterbodies(dataset, publication_catalogue,
                {directory.name for directory in successful_dirs}, backend='rust',
                rust_command=rust_command, reference=None, native_dataset_key=_native_region.key)
            del publication_catalogue
            stage_times['native_waterbody_preparation_seconds'] = round(time.perf_counter() - preparation_started, 3)
        if native_area_dataset_key is None:
            _native_region.close()
    stage_times["rivers_seconds"] = round(time.perf_counter() - stage_started, 3)
    stage_started = time.perf_counter()

    progress("Abschluss: Gewässerverarbeitung beendet; Nachbereitung beginnt …")
    if has_boundaries:
        progress("Abschluss: Bereichsmetadaten zuordnen …")
        if _native_area_index is not None:
            area_index = _native_area_index
        elif native_area_pbf_paths is not None:
            from .areas_rust import NativeAreaIndex
            area_index = NativeAreaIndex.from_pbf(native_area_pbf_paths,
                osmium_command=osmium_command, rust_command=rust_command)
        else:
            area_index = (AreaIndex(boundary_dataset) if areas_backend == "python" else
                          AreaIndex(boundary_dataset, backend=areas_backend, rust_command=rust_command))
        try:
            for position, case_dir in enumerate(successful_dirs, start=1):
                river_path = case_dir / "river.json"
                if model_adapter_backend(model_backend) != "python":
                    from .area_file_rust import enrich_area_file
                    enrich_area_file(river_path, case_dir.name, area_index, dataset.nodes,
                                     backend=model_adapter_backend(model_backend), rust_command=rust_command,
                                     **({'native_dataset_key':native_area_dataset_key}
                                        if native_area_dataset_key is not None else {}))
                else:
                    river = json.loads(river_path.read_text(encoding="utf-8"))
                    areas = area_index.intersect(river["main_path"], dataset.nodes)
                    river.setdefault("metadata", {})["traversed_areas"] = areas
                    for branch in river.get("branches", []):
                        branch["junction_areas"] = area_index.containing_point(
                            branch.get("junction_lon"),
                            branch.get("junction_lat"),
                        )
                    from .json_writer_rust import write_area_json
                    write_area_json(river, river_path, backend=model_adapter_backend(model_backend), rust_command=rust_command)
                if position % 5000 == 0 or position == len(successful_dirs):
                    progress(f"Abschluss: Bereichsmetadaten {position}/{len(successful_dirs)} Gewässer")
        finally:
            close_areas = getattr(area_index, "close", None)
            if close_areas is not None: close_areas()
        if native_area_dataset_key is not None:
            _native_region.close()
        stage_times["areas_seconds"] = round(time.perf_counter() - stage_started, 3)
        stage_started = time.perf_counter()

    if prepared_waterbodies is not None:
        # Area adapters have finished. The validated plan owns the waterbody
        # metadata it needs; subsequent catalogue writing reuses source geometry.
        dataset = OsmDataset()

    cache_state_started = time.perf_counter()
    if not resume:
        progress("Abschluss: Cache-Status und Datei-Prüfsummen schreiben …")
        reused_ids = {result["wikidata_id"] for result in results if result.get("reused")}
        for position, case_dir in enumerate(successful_dirs, start=1):
            if case_dir.name not in reused_ids or has_boundaries:
                save_state(case_dir, signatures[case_dir.name], case_dir.name, standalone_svg,
                           backend_context=backend_context)
            if position % 5000 == 0 or position == len(successful_dirs):
                progress(f"Abschluss: Cache-Status {position}/{len(successful_dirs)} Gewässer")

    stage_times["cache_state_seconds"] = round(time.perf_counter() - cache_state_started, 3)
    progress("Abschluss: Manifest erstellen …")
    manifest_started = time.perf_counter()
    manifest_path, manifest = write_manifest(
        successful_dirs, output_dir / "manifest.json",
        **({} if manifest_backend == "python" else {"backend": manifest_backend, "rust_command": rust_command}),
    )
    stage_times["manifest_seconds"] = round(time.perf_counter() - manifest_started, 3)
    successful_ids = {
        result["wikidata_id"] for result in results if result["status"] == "ok"
    }
    progress("Abschluss: Gewässerkatalog und Geometrien erstellen …")
    catalogue_geometry_started = time.perf_counter()
    catalogue_path, catalogue = write_catalogue(
        dataset,
        output_dir / "catalogue.geojson",
        successful_ids,
        region_bbox,
        source_catalogue=source_catalogue,
    )
    stage_times["catalogue_geometry_seconds"] = round(time.perf_counter() - catalogue_geometry_started, 3)
    progress("Abschluss: Verbundene stehende Gewässer und Kreisdiagramme aufbereiten …")
    waterbody_started = time.perf_counter()
    waterbody_findings = []
    if prepared_waterbodies is None:
        connected_waterbody_count = publish_connected_waterbodies(
            dataset, catalogue, manifest, output_dir, successful_ids, findings=waterbody_findings, standalone_svg=standalone_svg,
            **({} if connected_waterbodies_backend == "python" else
               {"backend": connected_waterbodies_backend, "rust_command": rust_command}),
        )
    else:
        connected_waterbody_count = _publish_prepared_waterbodies(
            prepared_waterbodies, catalogue, manifest, output_dir, findings=waterbody_findings,
            standalone_svg=standalone_svg, backend='rust', rust_command=rust_command)
    stage_times["connected_waterbodies_seconds"] = round(time.perf_counter() - waterbody_started, 3)
    progress(f"Gewässerflächen: {connected_waterbody_count} veröffentlicht; "
             f"{len(waterbody_findings)} Geometriehinweise (Details: build-report.json)")
    progress("Abschluss: Web-Index und Katalogkacheln erstellen …")
    web_catalogue_started = time.perf_counter()
    web_index_path, tile_count = write_web_catalogue(catalogue, manifest, output_dir,
        **({} if tiles_backend == "python" else {"backend": tiles_backend, "rust_command": rust_command,
                                               **({'input_files': True} if tiles_backend == 'rust' else {})}))
    stage_times["web_catalogue_seconds"] = round(time.perf_counter() - web_catalogue_started, 3)
    progress(f"Web-Index: {web_index_path}; {tile_count} Katalogkacheln")
    progress("Abschluss: Website und SEO-Seiten erstellen …")
    web_site_started = time.perf_counter()
    _versions, seo_river_count = prepare_web_site(web_dir, output_dir, site_url,
        **({} if model_backend == "python" else
           {"object_index_backend": model_adapter_backend(model_backend),
            "sitemap_backend": model_adapter_backend(model_backend),
            "html_backend": model_adapter_backend(model_backend), "rust_command": rust_command}))
    stage_times["web_site_seconds"] = round(time.perf_counter() - web_site_started, 3)
    progress(f"SEO-Seiten: {seo_river_count} Gewässer")

    deferrals.save()
    failures = [result for result in results if result["status"] == "error"]
    report = {
        "schema_version": REGIONAL_REPORT_SCHEMA_VERSION,
        "backends": backend_context,
        "generator": {"name": "osm-river-fahrplan", "version": __version__},
        "sources": list(source_names),
        "selection": {
            "region_bbox": list(region_bbox) if region_bbox else None,
            "source_catalogue_rivers": len(source_catalogue["features"]),
        },
        "qa": {
            "summary": {
                "findings": len(structural_findings),
                "errors": severity_counts["error"],
                "warnings": severity_counts["warning"],
            },
            "findings": [finding.as_dict() for finding in structural_findings],
        },
        "summary": {
            "catalogue_rivers": len(catalogue["features"]),
            "requested_rivers": len(requested_ids),
            "rendered_rivers": len(successful_ids),
            "newly_rendered_rivers": len(successful_ids) - reused_count,
            "reused_rivers": reused_count,
            "failed_rivers": len(failures),
            "incomplete_catalogue_geometries": sum(
                not feature["properties"]["geometry_complete"]
                for feature in catalogue["features"]
            ),
        },
        "rivers": results,
    }
    report["connected_waterbodies"] = {"published": connected_waterbody_count,
                                      "geometry_findings": waterbody_findings}
    if deferred_results:
        report["summary"]["deferred_rivers"] = sum(r["status"] == "deferred" for r in results)
        report["summary"]["review_required_rivers"] = sum(r["status"] == "review_required" for r in results)
        report["review_state_path"] = str(deferrals.path)
    if resume or incremental:
        report["summary"]["reused_rivers"] = reused_count
    if catchments:
        progress("Abschluss: Einzugsgebiete aufbereiten …")
        catchment_started = time.perf_counter()
        try:
            if catchments != "nlwkn":
                raise ValueError("Unsupported catchment source")
            from .catchment_batch import run_batch
            catchment_report = run_batch(
                output_dir, cache=catchment_cache or Path("var/catchments/nlwkn-all.geojson"),
                refresh=refresh_catchments, jobs=catchment_jobs or min(effective_jobs, 4), progress=progress,
            )
            report["catchments"] = {
                "status": "partial" if catchment_report["summary"].get("error") else "completed", "summary": catchment_report["summary"],
                "coverage_summary": catchment_report["coverage_summary"],
                "official_summary": catchment_report["official_summary"],
                "source": catchment_report["source"], "scope": catchment_report["scope"],
                "report": "catchments-report.json",
            }
        except Exception as error:
            report["catchments"] = {"status": "error", "message": str(error)}
            (output_dir / "catchments-report.json").write_text(json.dumps({
                "schema_version":1, "status":"error", "message":str(error),
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            progress(f"Einzugsgebiete: Fehler im optionalen Zusatzschritt: {error}")
        stage_times["catchments_seconds"] = round(time.perf_counter() - catchment_started, 3)
    progress("Abschluss: Build-Report schreiben …")
    report_path = output_dir / "build-report.json"
    stage_times["finalization_seconds"] = round(time.perf_counter() - stage_started - stage_times.get("catchments_seconds", 0), 3)
    site_build_seconds = round(time.perf_counter() - build_started, 3)
    total_run_seconds = round(
        site_build_seconds + (pbf_load_seconds or 0.0), 3
    )
    slowest_phase = _slowest_phase(stage_times, pbf_load_seconds)
    report["slowest_phase"] = slowest_phase
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    slowest_rivers = _slowest_rivers(river_times)
    metrics = {
        "schema_version": BUILD_METRICS_SCHEMA_VERSION,
        "pbf_load_seconds": (round(pbf_load_seconds, 3)
                             if pbf_load_seconds is not None else None),
        **stage_times,
        "total_build_seconds": site_build_seconds,
        "total_run_seconds": total_run_seconds,
        "parent_peak_rss_mib": _peak_rss_mib(),
        "jobs": effective_jobs,
        "jobs_requested": jobs,
        "native_worker_reuse": native_worker_reuse and effective_jobs > 1,
        "native_model_batch_size": native_model_batch_size,
        "native_model_workers": native_model_workers,
        "native_model_max_active_workers": max((batch['parallel']['max_active_workers']
            for batch in native_model_batches if batch.get('parallel')), default=0),
        "native_model_threads_started": sum(batch['parallel'].get('threads_started', 0)
            for batch in native_model_batches if batch.get('parallel')),
        "native_model_batch_requests": len(native_model_batches),
        "native_model_batch_seconds": round(sum(batch['seconds'] for batch in native_model_batches), 3),
        "native_model_batch_request_errors": sum(batch['request_error'] is not None for batch in native_model_batches),
        "job_limits": job_limits,
        "rivers": river_times,
        "slowest_rivers": slowest_rivers,
        "slowest_phase": slowest_phase,
        "newly_rendered_rivers": len(successful_ids) - reused_count,
    }
    metrics["reused_rivers"] = reused_count
    progress("Abschluss: Laufzeitdaten und komprimierte Details schreiben …")
    metrics_path = write_build_metrics(output_dir, metrics)
    progress(f"Manifest: {manifest_path}")
    progress(f"Catalogue: {catalogue_path}")
    progress(
        f"Structural QA: {len(structural_findings)} Findings "
        f"({severity_counts['error']} Fehler, "
        f"{severity_counts['warning']} Warnungen)"
    )
    progress(f"Build report: {report_path}")
    progress(f"Build metrics: {metrics_path}")
    progress(f"Gesamtzeit: {_format_duration(total_run_seconds)}")
    if slowest_phase:
        progress(f"Langsamste Phase: {slowest_phase['name']} ({slowest_phase['seconds']:.1f} s)")
    if slowest_rivers:
        progress("Langsamste Gewässer:")
        for position, item in enumerate(slowest_rivers, start=1):
            progress(
                f"  {position}. {item['name']} ({item['wikidata_id']}) – "
                f"{_format_duration(item['seconds'])}"
            )
    return report


def make_parser():
    parser = argparse.ArgumentParser(
        description="Regionale statische Fluss-Webseite aus OSM-PBFs erzeugen"
    )
    parser.add_argument(
        "--pbf-input",
        action="append",
        type=Path,
        required=True,
        help="regionaler OSM-PBF-Extrakt; kann mehrfach angegeben werden",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-engine", choices=["python", "rust"], default="rust",
                        help="Standard rust: nativer Build mit site/-Snapshot; python: ausdrücklicher Referenz-/Fallbackpfad")
    parser.add_argument("--runtime-config", type=Path, help="native GEOS-/PROJ-Hostkonfiguration für --build-engine rust")
    parser.add_argument("--web-assets", type=Path, help="eigener Webressourcenbestand für --build-engine rust")
    parser.add_argument("--review-state", type=Path, help="native Review-State-Datei; Standard neben dem Ausgabeordner")
    parser.add_argument("--osmium-command", default="osmium")
    parser.add_argument("--model-backend", choices=["python", "rust", "compare", "native"], default="python",
                        help="portierte Modell-, QA- und statische Exportstufen (Standard: python)")
    parser.add_argument("--areas-backend", choices=["python", "rust", "compare"],
                        help="Gebietszuordnung: Standard rust bei --model-backend native, sonst python")
    parser.add_argument("--regional-backend", choices=["python", "native"], default="python",
                        help="native: Region einmal im Worker halten; benötigt --model-backend native")
    from .native_memory import parse_budget
    parser.add_argument("--native-cache-mib", type=parse_budget, default="auto",
                        help="Rust-Build: auto aus verfügbarem RAM mit Reserve oder positive MiB-Zahl; "
                             "gemeinsames Schätzbudget, keine RSS-Grenze. Python-Steuerung: auto = bisherige 2048 MiB je Worker")
    parser.add_argument("--native-model-workers", type=int, default=1,
                        help="1–32 Rust-Modellthreads; >1 benötigt aktivierten nativen Modell-Batch (Standard: 1)")
    parser.add_argument("--native-model-batch-size", type=int, default=0,
                        help="experimentell: 1–1024 Modelle je Rust-Batch, benötigt native und jobs=1; 0: aus")
    parser.add_argument("--native-worker-reuse", action="store_true",
                        help="experimentell: private Rust-Worker über parallele native Flussjobs wiederverwenden")
    parser.add_argument("--rust-command", type=Path, help="Pfad zum nativen Worker")
    parser.add_argument("--structural-qa-backend", choices=["python", "rust", "compare"], default="python",
                        help="Strukturprüfung; rust ermöglicht native PBF-Vorbereitung ohne vollständige Python-Region")
    parser.add_argument(
        "--wikidata-id",
        action="append",
        dest="wikidata_ids",
        help="nur diese QID oder OSM-Kennung R123/W123 rendern; kann mehrfach angegeben werden",
    )
    parser.add_argument(
        "--region-bbox",
        type=parse_region_bbox,
        metavar="MIN_LON,MIN_LAT,MAX_LON,MAX_LAT",
        help="nur Gewässer rendern und veröffentlichen, die den Bereich schneiden",
    )
    parser.add_argument(
        "--layout-preset",
        choices=sorted(SVG_LAYOUT_PRESETS),
        default=DEFAULT_LAYOUT_PRESET,
        help="SVG-Layout: compact, wide oder metro mit diagonalen Anschlüssen",
    )
    parser.add_argument(
        "--vertical-scale",
        choices=VERTICAL_SCALE_MODES,
        default=DEFAULT_VERTICAL_SCALE,
    )
    parser.add_argument("--stylesheet", type=Path)
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL,
                        help="öffentliche Basis-URL für Canonicals und Sitemap")
    parser.add_argument(
        "--jobs", type=_parse_jobs, default="auto", metavar="N|auto",
        help=("parallele Flussprozesse; 'auto' reserviert 1 GiB RAM, rechnet "
              "mit 512 MiB je Worker und verwendet höchstens 4 (Standard: auto)"),
    )
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Rust: ausführliche Fortschritts-, Zeit- und Speichermeldungen")
    parser.add_argument("--stats", action="store_true",
                        help="Rust: Abschlussstatistik mit Abschnittszeiten und langsamsten Flüssen")
    parser.add_argument(
        "--resume", action="store_true",
        help="vollständige vorhandene Diagramme im Ausgabeordner wiederverwenden; nur mit denselben PBFs und Renderoptionen",
    )
    parser.add_argument("--incremental", action="store_true",
                        help="nur Gewässer mit veränderten OSM-Inhalten, Nachbarschaft, Rendercode oder Einstellungen neu bauen")
    parser.add_argument("--fail-on-render-error", action="store_true")
    parser.add_argument("--standalone-svg", action="store_true",
                        help="zusätzlich eigenständige SVG-Exporte mit direkten Links erzeugen")
    parser.add_argument("--catchments", choices=["nlwkn"], help="optional alle eindeutigen Einzugsgebiete nach dem Rendern importieren")
    parser.add_argument("--catchment-cache", type=Path, default=Path("var/catchments/nlwkn-all.geojson"))
    parser.add_argument("--refresh-catchments", action="store_true", help="amtlichen Cache erneut herunterladen")
    parser.add_argument("--catchment-jobs", type=int, help="parallele Einzugsgebiete, 1 bis 32; Standard höchstens 4 Render-Worker")
    return parser


def main():
    args = make_parser().parse_args()
    if args.build_engine == "rust":
        from .regional_native_cli import run
        return run(args, make_parser(), sys.argv[1:])
    if args.verbose or args.stats:
        make_parser().error("--verbose und --stats benötigen --build-engine rust")
    if args.native_cache_mib == "auto":
        args.native_cache_mib = 2048
    if args.runtime_config or args.web_assets or args.review_state:
        make_parser().error("--runtime-config, --web-assets und --review-state benötigen --build-engine rust")
    if args.model_backend != "python" and not args.rust_command:
        make_parser().error("--model-backend requires --rust-command")
    if args.areas_backend not in {None, "python"} and not args.rust_command:
        make_parser().error("--areas-backend requires --rust-command")
    if args.structural_qa_backend != "python" and not args.rust_command:
        make_parser().error("--structural-qa-backend requires --rust-command")
    if args.regional_backend == "native" and args.model_backend != "native":
        make_parser().error("--regional-backend native requires --model-backend native")
    if args.native_worker_reuse and args.regional_backend != "native":
        make_parser().error("--native-worker-reuse requires --regional-backend native")
    if (not 0 <= args.native_model_batch_size <= 1024 or
            (args.native_model_batch_size and (args.regional_backend != "native" or args.jobs != 1))):
        make_parser().error("--native-model-batch-size requires 0..1024, --regional-backend native and --jobs 1 when enabled")
    if (not 1 <= args.native_model_workers <= 32 or
            (args.native_model_workers > 1 and not args.native_model_batch_size)):
        make_parser().error("--native-model-workers requires 1..32 and an enabled native model batch")
    if args.native_cache_mib <= 0:
        make_parser().error("--native-cache-mib must be positive")
    if args.resume and (args.model_backend != "python" or args.structural_qa_backend != "python" or args.areas_backend not in {None, "python"}):
        make_parser().error("--resume cannot validate native backends; use --incremental")
    if args.catchment_jobs is not None and not 1 <= args.catchment_jobs <= 32:
        make_parser().error("--catchment-jobs benötigt einen Wert zwischen 1 und 32")
    quiet_status = _QuietStatus() if args.quiet else None
    started = time.perf_counter()

    def progress(message):
        if quiet_status is not None and message.startswith("Abschluss:"):
            quiet_status.set_phase(message)
        if not args.quiet:
            print(message, flush=True)

    try:
        if quiet_status is not None:
            print(
                f"Starte Regional-Build: {len(args.pbf_input)} PBF-Dateien, "
                f"Ausgabe {args.output}", flush=True,
            )
            quiet_status.start()
        pbf_started = time.perf_counter()
        dataset = None if args.regional_backend == "native" else OsmDataset()
        native_area_pbf = (args.regional_backend == "native"
                           and args.areas_backend in {None, "rust"})
        boundary_dataset = None if native_area_pbf else OsmDataset()
        for position, path in enumerate(args.pbf_input, start=1):
            progress(f"[{position}/{len(args.pbf_input)}] PBF: {path}")
            if dataset is not None:
                dataset.merge_dataset(
                    load_pbf_dataset(
                        path,
                        args.osmium_command,
                        REGIONAL_FILTER_EXPRESSIONS,
                    )
                )
            if boundary_dataset is not None:
                boundary_dataset.merge_dataset(
                    load_pbf_dataset(path, args.osmium_command,
                                     BOUNDARY_FILTER_EXPRESSIONS)
                )
            if dataset is not None:
                progress(
                    f"  Datensatz: {len(dataset.nodes)} Nodes, "
                    f"{len(dataset.ways)} Ways, "
                    f"{len(dataset.relations)} Relationen"
                )
        report = build_regional_site(
            dataset,
            args.output,
            default_web_dir(),
            wikidata_ids=args.wikidata_ids,
            source_names=[path.name for path in args.pbf_input],
            progress=progress,
            layout_preset=args.layout_preset,
            vertical_scale=args.vertical_scale,
            stylesheet_path=args.stylesheet,
            region_bbox=args.region_bbox,
            pbf_load_seconds=time.perf_counter() - pbf_started,
            jobs=args.jobs,
            boundary_dataset=boundary_dataset,
            native_area_pbf_paths=args.pbf_input if native_area_pbf else None,
            site_url=args.site_url,
            resume=args.resume,
            incremental=args.incremental,
            standalone_svg=args.standalone_svg,
            catchments=args.catchments,
            catchment_cache=args.catchment_cache,
            refresh_catchments=args.refresh_catchments,
            catchment_jobs=args.catchment_jobs,
            regional_backend=args.regional_backend,
            native_cache_mib=args.native_cache_mib,
            native_worker_reuse=args.native_worker_reuse,
            native_model_batch_size=args.native_model_batch_size,
            native_model_workers=args.native_model_workers,
            native_region_pbf_paths=args.pbf_input if args.regional_backend == "native" else None,
            osmium_command=args.osmium_command,
            areas_backend=args.areas_backend,
            structural_qa_backend=args.structural_qa_backend,
            rust_command=args.rust_command,
            **({} if args.model_backend == "python" else
               {"model_backend": args.model_backend}),
        )
        summary = report["summary"]
        if quiet_status is not None:
            quiet_status.stop()
        if args.catchments and quiet_status is not None:
            catchment_result = report.get("catchments", {})
            if catchment_result.get("status") == "error":
                print(f"Einzugsgebiete: fehlgeschlagen: {catchment_result['message']}", flush=True)
            else:
                counts = catchment_result.get("summary", {})
                print(f"Einzugsgebiete: {counts.get('imported', 0)} neu, "
                      f"{counts.get('reused', 0)} wiederverwendet; "
                      f"Details: {args.output / 'catchments-report.json'}", flush=True)
        print(
            f"Fertig: {summary['newly_rendered_rivers']} neu gebaut, "
            f"{summary['reused_rivers']} wiederverwendet, "
            f"{summary['failed_rivers']} Fehler, "
            f"{summary['requested_rivers']} verarbeitet, "
            f"{summary['catalogue_rivers']} Gewässer im Katalog",
            flush=True,
        )
        if summary.get("deferred_rivers") or summary.get("review_required_rivers"):
            print(f"Zurückgestellt: {summary.get('deferred_rivers', 0)}; "
                  f"erneut prüfen: {summary.get('review_required_rivers', 0)}", flush=True)
            for river in report["rivers"]:
                if river["status"] in {"deferred", "review_required"}:
                    print(f"  {river['name']} ({river['wikidata_id']}): {river['message']}", flush=True)
        if quiet_status is not None:
            metrics = json.loads(
                (args.output / "build-metrics.json").read_text(encoding="utf-8")
            )
            print(f"Gesamtzeit: {_format_duration(metrics['total_run_seconds'])}", flush=True)
            phase = report.get("slowest_phase")
            if phase:
                print(f"Langsamste Phase: {phase['name']} ({phase['seconds']:.1f} s)", flush=True)
            failures = [river for river in report["rivers"] if river["status"] == "error"]
            for river in failures[:5]:
                print(
                    f"  Fehler {river['name']} ({river['wikidata_id']}): "
                    f"{river['message']}", flush=True,
                )
            if len(failures) > 5:
                print(f"  Weitere Fehler: {len(failures) - 5} (siehe build-report.json)", flush=True)
            if metrics["slowest_rivers"]:
                print("Langsamste Gewässer:", flush=True)
                for river in metrics["slowest_rivers"]:
                    print(
                        f"  {river['name']} ({river['wikidata_id']}): "
                        f"{_format_duration(river['seconds'])}",
                        flush=True,
                    )
                if metrics.get("reused_rivers"):
                    print("Laufzeiten wiederverwendeter Gewässer enthalten nur die Prüfung der Dateien.", flush=True)
        return int(args.fail_on_render_error and summary["failed_rivers"] > 0)
    except KeyboardInterrupt:
        if quiet_status is not None:
            quiet_status.stop()
        print(f"\nAbgebrochen nach {_format_duration(time.perf_counter() - started)}.", flush=True)
        return 130
    except Exception as exc:
        if quiet_status is not None:
            quiet_status.stop()
        print(f"Fehler nach {_format_duration(time.perf_counter() - started)}: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


