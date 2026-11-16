"""Native artifact reading and manifest decisions; preserve JSON field order."""
import os
import json
from pathlib import Path
from . import __version__
from .graph_rust import _run
from .artifact_writes import staged_artifact


def collect(case_dirs, base_dir, *, mode, backend, rust_command, reference, output_path=None):
    if backend not in {"python", "rust", "compare"}:
        raise ValueError("unknown manifest backend")
    if backend == "python":
        return reference()
    request = {"schema_version": 48, "mode": mode, "case_dirs": [os.fspath(p) for p in case_dirs],
               "base_dir": os.fspath(base_dir), "generator_version": __version__}
    if output_path is not None:
        request["schema_version"] = 51
        request["output_path"] = os.fspath(output_path)

    def entry(value):
        fields = ["wikidata_id", "name", "length_km", "source_kind", "bbox", "osm_way_ids", "osm_relation_ids", "lawa_ids", "geojson_schema_version", "artifacts"]
        required = set(fields)
        if (type(value) is not dict or not required <= value.keys()
                or value.keys() - required - {"river_id", "mouth_receiver_name", "mouth_way_id", "search_names"}):
            raise ValueError("invalid native manifest entry")
        if "mouth_receiver_name" in value and (
            type(value["mouth_receiver_name"]) is not str or not value["mouth_receiver_name"]
        ):
            raise ValueError("invalid native manifest mouth receiver name")
        artifacts = value["artifacts"]
        order = ["svg", "river_json", "geojson"]
        if type(artifacts) is not dict or set(artifacts) not in (set(order), set(order) | {"standalone_svg"}):
            raise ValueError("invalid native manifest artifacts")
        if "standalone_svg" in artifacts: order.append("standalone_svg")
        for path in artifacts.values():
            if type(path) is not str or not path or path.startswith("/") or ".." in path.split("/"):
                raise ValueError("invalid native manifest artifact path")
        result = {key: value[key] for key in fields}
        result["artifacts"] = {key: artifacts[key] for key in order}
        if "river_id" in value: result["river_id"] = value["river_id"]
        if "mouth_receiver_name" in value:
            result["mouth_receiver_name"] = value["mouth_receiver_name"]
        if "mouth_way_id" in value:
            way = value["mouth_way_id"]
            if (type(way) is not int or type(value["osm_way_ids"]) is not list
                    or way not in value["osm_way_ids"]):
                raise ValueError("invalid native manifest mouth way")
            result["mouth_way_id"] = way
        if "search_names" in value:
            names = value["search_names"]
            if (type(names) is not list or not names
                    or any(type(name) is not str or not name for name in names)
                    or names != sorted(set(names))):
                raise ValueError("invalid native manifest search names")
            result["search_names"] = names
        return result

    def decode(value):
        field = "entry" if mode == "entry" else "manifest"
        if (type(value) is not dict or set(value) != {"schema_version", field}
                or type(value["schema_version"]) is not int or value["schema_version"] != 1):
            raise ValueError("invalid native manifest response")
        if mode == "entry": return entry(value[field])
        manifest = value[field]
        if (type(manifest) is not dict or set(manifest) != {"schema_version", "generator", "rivers"}
                or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
                or manifest["generator"] != {"name": "osm-river-fahrplan", "version": __version__}
                or type(manifest["rivers"]) is not list):
            raise ValueError("invalid native manifest collection")
        entries = [entry(e) for e in manifest["rivers"]]
        ids = [e.get("river_id") or e["wikidata_id"] for e in entries]
        if any(type(i) is not str or not i for i in ids) or ids != sorted(set(ids)):
            raise ValueError("invalid native manifest identity order")
        return {"schema_version": 1, "generator": {"name": "osm-river-fahrplan", "version": __version__}, "rivers": entries}

    with staged_artifact(output_path) as staged:
        if staged is not None:
            request["output_path"] = os.fspath(staged)
        actual = _run(rust_command, "--manifest", request, 300, decoder=decode)
        if backend == "compare":
            expected = reference()
            if actual != expected:
                raise ValueError("Rust/Python manifest mismatch")
            if output_path is not None and staged.read_bytes() != (json.dumps(expected, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"):
                raise ValueError("Rust/Python manifest file mismatch")
            return expected
        return actual
