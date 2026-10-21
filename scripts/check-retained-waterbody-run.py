"""Instrument one fresh regional CLI run; pass normal regional arguments through.

Use --control-transport to execute the schema-54 adapter at the same early
preparation point. Preparation RPC frames are counted separately from publication
exports. Memory sampling includes this process and its descendants, resolving host /proc PID values.
Use --control-provenance to retain schema 109 but restore the schema-108
coordinate/topology export. Publication file and pipe bytes are reported apart.
Use --control-publication to restore the previous per-artifact native loop.
All RPC frames within waterbody publication are recorded separately.
Use --control-tile-inputs to restore inline schema 53 for catalogue tiles.
Tile RPC frames and input file descriptors are recorded separately.
Use --control-object-publication to keep schema-113 scans and Python shard/cache writers.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

from riverfahrplan import connected_waterbodies_rust as native
from riverfahrplan import regional
from riverfahrplan import connected_waterbodies as water
from riverfahrplan import web_assets
from riverfahrplan.native_regional import RetainedRegionalIndex
from riverfahrplan.worker_session import RustWorkerSession


def status(path):
    return dict(line.split(':', 1) for line in path.read_text().splitlines() if ':' in line)


class Input:
    def __init__(self, stream, session):
        self.stream, self.session = stream, session

    def write(self, value):
        self.session._measurement_send_bytes = len(value)
        return self.stream.write(value)

    def __getattr__(self, name):
        return getattr(self.stream, name)


class Responses:
    def __init__(self, queue, session):
        self.queue, self.session = queue, session

    def get(self, *a, **kw):
        kind, payload = self.queue.get(*a, **kw)
        if kind == 'response':
            self.session._measurement_receive_bytes = len(payload)
        return kind, payload

    def put(self, *a, **kw):
        return self.queue.put(*a, **kw)


def main():
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument('--measurement', type=Path, required=True)
    controls = parser.add_mutually_exclusive_group()
    controls.add_argument('--control-transport', action='store_true')
    controls.add_argument('--control-provenance', action='store_true')
    controls.add_argument('--control-publication', action='store_true')
    controls.add_argument('--control-tile-inputs', action='store_true')
    controls.add_argument('--control-object-index', action='store_true')
    controls.add_argument('--control-object-publication', action='store_true')
    controls.add_argument('--control-sitemap', action='store_true')
    controls.add_argument('--control-seo-html', action='store_true')
    parser.add_argument('--guard-bytes', type=int, default=7 * 1024**3)
    options, arguments = parser.parse_known_args()
    sys.argv = [sys.argv[0], "--build-engine", "python", *arguments]
    sessions, frames, manifests, final_stats, publications = [], [], [], [], []
    init, operation, close = RustWorkerSession.__init__, RustWorkerSession.operation, RustWorkerSession.close
    prepare = native.prepare
    write_manifest = regional.write_manifest
    publication_dataset = RetainedRegionalIndex.publication_dataset
    publish = water._publish_prepared_waterbodies
    publication_frames = []
    tile_frames = []
    object_frames, object_measurements = [], []
    sitemap_frames, sitemap_measurements = [], []
    write_sitemaps = web_assets._write_sitemaps
    html_frames, html_measurements = [], []
    write_html = web_assets._write_seo_html
    build_object_index = web_assets.build_object_index
    write_web_catalogue = regional.write_web_catalogue
    publishing = False

    def initialize(self, *a, **kw):
        init(self, *a, **kw)
        self.process.stdin = Input(self.process.stdin, self)
        self._responses = Responses(self._responses, self)
        sessions.append(self)

    def measured(self, packet, **kw):
        relevant = (packet['op'] == 'dataset_waterbody_prepare' or
                    (packet['op'] == 'call' and packet.get('mode') == '--connected-waterbodies'
                     and packet['request'].get('mode') == 'prepare'))
        value = operation(self, packet, **kw)
        if packet['op'] == 'call' and packet.get('mode') in {'--object-index', '--object-publication'}:
            request = packet['request']
            files = (request['files'] if request['schema_version'] == 113 else
                     [{'bytes': r['stamp'][2]} for r in request['records'] if r['keys'] is None])
            object_frames.append({'schema_version': request['schema_version'],
                'files': len(files), 'input_bytes': sum(f['bytes'] for f in files),
                'request_frame_bytes': self._measurement_send_bytes,
                'response_frame_bytes': self._measurement_receive_bytes})
        if packet['op'] == 'call' and packet.get('mode') == '--seo-html':
            html_frames.append({'schema_version': packet['request']['schema_version'],
                'records': len(packet['request']['records']),
                'template_bytes': sum(t['bytes'] for t in packet['request']['templates']),
                'request_frame_bytes': self._measurement_send_bytes,
                'response_frame_bytes': self._measurement_receive_bytes})
        if packet['op'] == 'call' and packet.get('mode') == '--sitemap':
            sitemap_frames.append({'schema_version': packet['request']['schema_version'],
                'request_frame_bytes': self._measurement_send_bytes,
                'response_frame_bytes': self._measurement_receive_bytes})
        if packet['op'] == 'call' and packet.get('mode') == '--web-catalogue':
            request = packet['request']
            tile_frames.append({'schema_version': request['schema_version'],
                'request_frame_bytes': self._measurement_send_bytes,
                'response_frame_bytes': self._measurement_receive_bytes,
                'input_files': {key: request[key] for key in ('catalogue_file', 'manifest_file') if key in request}})
        if publishing:
            publication_frames.append({'operation':packet['op'], 'mode':packet.get('mode'),
                'request_frame_bytes':self._measurement_send_bytes,
                'response_frame_bytes':self._measurement_receive_bytes})
        if packet['op'] == 'dataset_publication_file':
            publications.append({'schema_version':value['schema_version'], 'file_bytes':value['bytes'],
                'counts':value['counts'], 'chunks':value['chunks'],
                'request_frame_bytes':self._measurement_send_bytes,
                'response_frame_bytes':self._measurement_receive_bytes})
        if relevant:
            plan = value['plan'] if packet['op'] == 'dataset_waterbody_prepare' else value['result']['result']
            frames.append({'operation': packet['op'], 'request_frame_bytes': self._measurement_send_bytes,
                'response_frame_bytes': self._measurement_receive_bytes,
                'osm_arrays_in_request': sorted({'nodes', 'ways', 'relations'} & packet['request'].keys()),
                'canonical_plan_sha256': hashlib.sha256(json.dumps(plan, ensure_ascii=False, allow_nan=False,
                    sort_keys=True, separators=(',', ':')).encode()).hexdigest()})
        return value

    def finish(self):
        if not self._closed:
            final_stats.append(operation(self, {'op': 'stats'}))
        close(self)

    def control(*a, **kw):
        kw.pop('native_dataset_key', None)
        return prepare(*a, **kw)

    def publication(*a, **kw):
        if options.control_provenance or options.control_transport:
            kw.pop('provenance_only', None)
        return publication_dataset(*a, **kw)

    def manifest(*a, **kw):
        manifests.extend(session.stats() for session in sessions if not session._closed)
        return write_manifest(*a, **kw)

    def tiles(*a, **kw):
        if options.control_tile_inputs:
            kw['input_files'] = False
        return write_web_catalogue(*a, **kw)

    def objects(destination, entries, **kw):
        model_paths = {(Path(destination) / e['artifacts']['river_json']).resolve()
            for e in entries if e.get('artifacts', {}).get('river_json')}
        read_text = Path.read_text
        reads = {'files': 0, 'bytes': 0}
        def reading(path, *a, **k):
            content = read_text(path, *a, **k)
            if path.resolve() in model_paths:
                reads['files'] += 1
                reads['bytes'] += path.stat().st_size
            return content
        if options.control_object_index:
            kw = {'backend': 'python'}
        elif options.control_object_publication:
            kw['_native_publication'] = False
        started = time.perf_counter()
        with patch.object(Path, 'read_text', reading):
            result = build_object_index(destination, entries, **kw)
        object_measurements.append({'seconds': time.perf_counter() - started,
            'python_model_reads': reads, 'manifest_model_paths': len(model_paths)})
        return result

    def html(destination, entries, versions, site_url, **kw):
        started = time.perf_counter()
        if options.control_seo_html: kw = {}
        result = write_html(destination, entries, versions, site_url, **kw)
        html_measurements.append({'seconds': time.perf_counter() - started})
        return result

    def sitemaps(destination, urls, site_url, **kw):
        started = time.perf_counter()
        if options.control_sitemap:
            kw = {}
        result = write_sitemaps(destination, urls, site_url, **kw)
        # build_seo_files skips its Python robots writer when configured native.
        if options.control_sitemap:
            web_assets._write_robots(destination, site_url)
        sitemap_measurements.append({'seconds': time.perf_counter() - started})
        return result

    def publication_phase(*a, **kw):
        nonlocal publishing
        publishing = True
        try:
            method = water._publish_prepared_waterbodies_reference if options.control_publication else publish
            return method(*a, **kw)
        finally:
            publishing = False

    done = threading.Event()
    memory = {'peak_rss_bytes': 0, 'samples': 0, 'maximum_processes': 0, 'guard_triggered': False,
              'sample_interval_seconds': .05, 'scope': 'sum of sampled process-tree RSS; shared pages may count multiple times'}
    host_pid = int(status(Path('/proc/self/status'))['Pid'])
    def watch():
        while not done.is_set():
            processes = {}
            for path in Path('/proc').glob('[0-9]*/status'):
                try:
                    row = status(path)
                    processes[int(row['Pid'])] = (int(row['PPid']), int(row.get('VmRSS', '0 kB').split()[0]) * 1024)
                except (OSError, ValueError, KeyError):
                    continue
            owned = {host_pid}
            while True:
                children = {pid for pid, (parent, _) in processes.items() if parent in owned}
                if children <= owned:
                    break
                owned |= children
            rss = sum(processes.get(pid, (0, 0))[1] for pid in owned)
            memory['peak_rss_bytes'] = max(memory['peak_rss_bytes'], rss)
            memory['maximum_processes'] = max(memory['maximum_processes'], len(owned))
            memory['samples'] += 1
            if rss > options.guard_bytes:
                memory['guard_triggered'] = True
                for session in sessions:
                    session._abort()
                break
            done.wait(.05)
    watcher = threading.Thread(target=watch, daemon=True)
    started = time.perf_counter()
    watcher.start()
    try:
        with patch.object(RustWorkerSession, '__init__', initialize), patch.object(RustWorkerSession, 'operation', measured), \
             patch.object(RustWorkerSession, 'close', finish), patch.object(regional, 'write_manifest', manifest), \
             patch.object(RetainedRegionalIndex, 'publication_dataset', publication), \
             patch.object(water, '_publish_prepared_waterbodies', publication_phase), \
             patch.object(regional, '_publish_prepared_waterbodies', publication_phase), \
             patch.object(regional, 'write_web_catalogue', tiles), \
             patch.object(web_assets, '_write_seo_html', html), \
             patch.object(web_assets, '_write_sitemaps', sitemaps), \
             patch.object(web_assets, 'build_object_index', objects), \
             patch.object(native, 'prepare', control if options.control_transport else prepare):
            code = regional.main()
    finally:
        seconds = time.perf_counter() - started
        done.set()
        watcher.join(timeout=2)
    value = {'mode': ('adapter-control' if options.control_transport else
                     'inline-tile-control' if options.control_tile_inputs else
                     'python-object-index-control' if options.control_object_index else
                     'scanned-object-publication-control' if options.control_object_publication else
                     'full-publication-control' if options.control_provenance else
                     'per-artifact-publication-control' if options.control_publication else 'retained'), 'exit_code': code,
             'cli_seconds': seconds, 'frames': frames, 'publication_files':publications, 'memory': memory,
             'source_state_before_manifest': manifests, 'state_before_shutdown': final_stats,
             'all_workers_exited': all(s.process.poll() is not None for s in sessions)}
    value['publication_rpc_frames'] = publication_frames
    value['tile_rpc_frames'] = tile_frames
    value['object_index_rpc_frames'] = object_frames
    value['object_index_measurements'] = object_measurements
    value['seo_html_rpc_frames'] = html_frames
    value['seo_html_measurements'] = html_measurements
    value['sitemap_rpc_frames'] = sitemap_frames
    value['sitemap_measurements'] = sitemap_measurements
    options.measurement.parent.mkdir(parents=True, exist_ok=True)
    options.measurement.write_text(json.dumps(value, indent=2) + '\n')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
