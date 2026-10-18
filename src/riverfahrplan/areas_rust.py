"""Native boundary area queries using the exact reference GEOS runtime."""
from .graph_rust import _run
from .worker_session import RustWorkerSession
from uuid import uuid4
from .passage_polygons import geos_runtime


def _reference(value):
    # Preserve Python's accepted numeric spelling without evaluating area rules.
    # Invalid values remain raw: Rust rejects them only when the relation uses them.
    try:
        return int(value)
    except (ValueError, TypeError, OverflowError):
        return value


class NativeAreaIndex:
    def __init__(self, dataset, *, backend, rust_command):
        from .areas import PythonAreaIndex
        self.backend = backend
        self.rust_command = rust_command
        self._key = None
        self._closed = False
        self.reference = PythonAreaIndex(dataset) if backend == "compare" else None
        library, version = geos_runtime()
        # Snapshot raw inputs at construction, matching the legacy geometry index.
        self.request = {
            "schema_version": 44, "geos_library": library, "geos_version": version,
            "nodes": [{"id": key, "lon": node.lon, "lat": node.lat}
                      for key, node in dataset.nodes.items()],
            "ways": [{"key": key, "id": way.osm_id, "nodes": list(way.node_ids),
                      "tags": dict(way.tags)} for key, way in dataset.ways.items()],
            "relations": [{"id": rel.osm_id, "tags": dict(rel.tags),
                           "members": [{"object_type": member.get("type"),
                                        "reference": _reference(member.get("ref")),
                                        "role": member.get("role")} for member in rel.members]}
                          for rel in dataset.relations.values()],
        }
        self._allowed = {(obj['id'], kind): dict(obj['tags'])
                         for kind, collection in (('way', self.request['ways']), ('relation', self.request['relations']))
                         for obj in collection}
        try:
            self.areas = self._query("index", [])
        except BaseException:
            self.close()
            raise
        if self.reference is not None and self.areas != self.reference.areas:
            self.close()
            raise ValueError("Rust/Python area index mismatch")
        if self.reference is not None:
            self.areas = self.reference.areas
        else:
            order = ('object_type', 'osm_id', 'category', 'name', 'wikidata_id', 'admin_level', 'boundary')
            self.areas = [{key: area[key] for key in order} for area in self.areas]
        self._records = {(a["object_type"], a["osm_id"]): a for a in self.areas}
        self._file_snapshot = self._file_metadata()

    @classmethod
    def from_pbf(cls, paths, *, osmium_command, rust_command):
        """Use native source metadata; queries validate against its initial manifest.

        Independent Python source/geometry comparison remains available through
        the dataset-based compare backend.
        """
        if not isinstance(rust_command, RustWorkerSession):
            raise ValueError('PBF area index requires a RustWorkerSession')
        self = cls.__new__(cls)
        self.backend = 'rust'
        self.rust_command = rust_command
        self._key = None
        self._closed = False
        self.reference = None
        self._allowed = None
        library, version = geos_runtime()
        self.request = {'paths': [str(path) for path in paths], 'osmium_command': str(osmium_command),
                        'geos_library': library, 'geos_version': version}
        try:
            self.areas = self._query('index', [])
            order = ('object_type', 'osm_id', 'category', 'name', 'wikidata_id', 'admin_level', 'boundary')
            self.areas = [{key: area[key] for key in order} for area in self.areas]
            self._records = {(a['object_type'], a['osm_id']): a for a in self.areas}
            self._file_snapshot = self._file_metadata()
        except BaseException:
            self.close()
            raise
        return self

    def _file_metadata(self):
        return tuple((key, tuple((field, type(value), value) for field, value in record.items()))
                     for key, record in self._records.items())

    def can_enrich_file(self, command):
        if self._closed: raise ValueError('native area index is closed')
        # Public records are mutable. Preserve their values and insertion order
        # through the existing adapter if the caller changes them.
        return (isinstance(command, RustWorkerSession) and command is self.rust_command
                and self._key is not None and self._file_metadata() == self._file_snapshot)

    def _decode(self, mode, value):
        fields = {"object_type", "osm_id", "category", "name", "wikidata_id", "admin_level", "boundary"}
        allowed = self._allowed

        if (type(value) is not dict or set(value) != {"schema_version", "areas"}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1
                or type(value["areas"]) is not list):
            raise ValueError("invalid native area response")
        if allowed is None:
            # Initial metadata is native-owned. Validate the complete compact
            # manifest before using it as the immutable query whitelist.
            identities = set()
            for area in value['areas']:
                if (type(area) is not dict or set(area) != fields
                        or type(area['osm_id']) is not int
                        or type(area['object_type']) is not str or area['object_type'] not in {'way', 'relation'}
                        or any(area[k] is not None and type(area[k]) is not str
                               for k in ('name', 'wikidata_id', 'admin_level', 'boundary'))
                        or not ((area['category'] == 'protected' and area['boundary'] in {'national_park', 'protected_area'})
                                or (area['category'] == 'administrative' and area['boundary'] == 'administrative'
                                    and area['admin_level'] not in {None, '2', '4'}))
                        or (area['osm_id'], area['object_type']) in identities):
                    raise ValueError('invalid native PBF area manifest')
                identities.add((area['osm_id'], area['object_type']))
            self._allowed = {(a['osm_id'], a['object_type']): {
                'name': a['name'], 'wikidata': a['wikidata_id'],
                'admin_level': a['admin_level'], 'boundary': a['boundary']} for a in value['areas']}
        expected_sources = self._allowed
        for area in value["areas"]:
            expected_fields = fields | ({"match"} if mode == "point" else set())
            if (type(area) is not dict or set(area) != expected_fields
                    or type(area["osm_id"]) is not int or type(area["object_type"]) is not str
                    or (area["osm_id"], area["object_type"]) not in expected_sources
                    or area["category"] not in {"administrative", "protected"}
                    or mode == "point" and area["match"] not in {"interior", "boundary"}):
                raise ValueError("invalid native area identity")
            tags = expected_sources[area["osm_id"], area["object_type"]]
            if any(area[key] != tags.get(tag) for key, tag in
                   (("name", "name"), ("wikidata_id", "wikidata"),
                    ("admin_level", "admin_level"), ("boundary", "boundary"))):
                raise ValueError("invalid native area metadata")
        if mode != "index" and value["areas"] != sorted(value["areas"], key=lambda a: (
                a["category"], a["admin_level"] or "", a["name"] or "", a["object_type"], a["osm_id"])):
            raise ValueError("invalid native area order")
        return value["areas"]

    def _query(self, mode, coordinates):
        allowed = self._allowed
        if self._closed: raise ValueError('native area index is closed')
        if isinstance(self.rust_command, RustWorkerSession):
            if self._key is None:
                if mode != 'index': raise ValueError('native area index is not initialized')
                key = 'areas-' + uuid4().hex
                pbf = allowed is None
                value = (self.rust_command.area_index_pbf(key, self.request) if pbf else
                         self.rust_command.area_index(key, {**self.request, 'mode': 'index', 'coordinates': []}))
                self._key = key
                if (type(value) is not dict or set(value) != {'schema_version', 'key', 'estimated_bytes', 'result'}
                        or type(value['schema_version']) is not int or value['schema_version'] != (103 if pbf else 101)
                        or value['key'] != self._key or type(value['estimated_bytes']) is not int or value['estimated_bytes'] <= 0):
                    raise ValueError('invalid retained area index response')
                self.estimated_bytes = value['estimated_bytes']
            else:
                value = self.rust_command.area_query(self._key, mode, coordinates)
                if (type(value) is not dict or set(value) != {'schema_version', 'key', 'result'}
                        or type(value['schema_version']) is not int or value['schema_version'] != 102 or value['key'] != self._key):
                    raise ValueError('invalid retained area query response')
            result = self._decode(mode, value['result'])
            # Validation needs only tag snapshots, not repeated source geometry.
            if mode == 'index': self.request = None
            return result
        return _run(self.rust_command, "--areas", {**self.request, "mode": mode,
                    "coordinates": coordinates}, 300, decoder=lambda value: self._decode(mode, value))

    def _intersections(self, values):
        result = [self._records[a['object_type'], a['osm_id']] for a in values]
        result.sort(key=lambda a: (a['category'], a['admin_level'] or '', a['name'] or '', a['object_type'], a['osm_id']))
        return result

    def _points(self, values):
        result = [{**self._records[a['object_type'], a['osm_id']], 'match': a['match']} for a in values]
        result.sort(key=lambda a: (a['category'], a['admin_level'] or '', a['name'] or '', a['object_type'], a['osm_id']))
        return result

    def intersect_and_points(self, path, nodes, points):
        """One ordered batch per river, split at the native 1024-query bound."""
        if self._closed: raise ValueError('native area index is closed')
        points = list(points)
        if not isinstance(self.rust_command, RustWorkerSession):
            return {'traversed_areas': self.intersect(path, nodes),
                    'junction_areas': [self.containing_point(lon, lat) for lon, lat in points]}
        if self._key is None: raise ValueError('native area index is not initialized')
        coordinates = [] if any(n not in nodes for n in path) else [(nodes[n].lon, nodes[n].lat) for n in path]
        queries = [{'schema_version': 102, 'mode': 'intersect', 'coordinates': coordinates}]
        queries += [{'schema_version': 102, 'mode': 'point',
                     'coordinates': [] if lon is None or lat is None else [[lon, lat]]} for lon, lat in points]
        decoded = []
        for offset in range(0, len(queries), 1024):
            group = queries[offset:offset+1024]
            value = self.rust_command.area_query_batch(self._key, group)
            if (type(value) is not dict or set(value) != {'schema_version', 'key', 'results'}
                    or type(value['schema_version']) is not int or value['schema_version'] != 104
                    or value['key'] != self._key or type(value['results']) is not list
                    or len(value['results']) != len(group)):
                raise ValueError('invalid native area batch response')
            decoded.extend(self._decode(q['mode'], result) for q, result in zip(group, value['results']))
        result = {'traversed_areas': self._intersections(decoded[0]),
                  'junction_areas': [self._points(values) for values in decoded[1:]]}
        if self.reference is not None:
            expected = {'traversed_areas': self.reference.intersect(path, nodes),
                        'junction_areas': [self.reference.containing_point(lon, lat) for lon, lat in points]}
            if result != expected: raise ValueError('Rust/Python area batch mismatch')
            return expected
        return result

    def close(self):
        if self._closed: return
        self._closed = True
        key, self._key = self._key, None
        if key is not None and not self.rust_command._closed:
            self.rust_command.drop(key)

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
    def __del__(self):
        try: self.close()
        except Exception: pass

    def intersect(self, path, nodes):
        coordinates = [] if any(n not in nodes for n in path) else [(nodes[n].lon, nodes[n].lat) for n in path]
        actual = self._query("intersect", coordinates)
        actual = self._intersections(actual)
        if self.reference is not None:
            expected = self.reference.intersect(path, nodes)
            if actual != expected:
                raise ValueError("Rust/Python area intersection mismatch")
            return expected
        return actual

    def containing_point(self, lon, lat):
        actual = self._query("point", [] if lon is None or lat is None else [[lon, lat]])
        actual = self._points(actual)
        if self.reference is not None:
            expected = self.reference.containing_point(lon, lat)
            if actual != expected:
                raise ValueError("Rust/Python area point mismatch")
            return expected
        return actual
