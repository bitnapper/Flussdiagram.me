from pathlib import Path
import subprocess
import tempfile

from .feature_specs import regional_pbf_feature_filters
from .osm import OsmDataset


# Osmium expressions are ORed. QID-tagged ways and relations form catalogue
# candidates; all waterway relations are also retained so their identity and
# complete member geometry remain available when the QID sits on a member way.
OSMIUM_FILTER_EXPRESSIONS = (
    "wr/wikidata",
    "r/type=waterway",
    "r/waterway",
    "r/barrier=weir,dam",
)

# The regional renderer additionally needs the nearby network, water areas and
# linear structures that the per-river Overpass queries would normally return.
REGIONAL_FILTER_EXPRESSIONS = (
    *regional_pbf_feature_filters(),
    "w/waterway",
    "r/type=waterway",
    "r/waterway",
    "r/barrier=weir,dam",
    "wr/natural=water",
    "wr/water",
    "w/natural=coastline",
    "w/barrier=weir,dam",
    # Grade-separated ways usually have no shared node with the waterway.
    # Keep their geometry so the per-river subset can test real crossings.
    "w/bridge",
)

# Extract boundaries separately: their member geometries must not be copied
# into each river's network subset.
BOUNDARY_FILTER_EXPRESSIONS = (
    "wr/boundary=administrative,national_park,protected_area",
)


def osmium_filter_command(
    path,
    osmium_command="osmium",
    expressions=OSMIUM_FILTER_EXPRESSIONS,
):
    return [
        str(osmium_command),
        "tags-filter",
        "--no-progress",
        "-f",
        "osm",
        "-o",
        "-",
        str(Path(path)),
        *expressions,
    ]


def load_pbf_dataset(
    path,
    osmium_command="osmium",
    expressions=OSMIUM_FILTER_EXPRESSIONS,
):
    """Extract selected OSM objects from a PBF and return an OsmDataset."""
    return _read_filtered_pbf(path, osmium_command, expressions, OsmDataset())


def _read_filtered_pbf(path, osmium_command, expressions, dataset):
    path = Path(path)
    if not path.is_file():
        raise OSError(f"PBF input does not exist: {path}")

    command = osmium_filter_command(path, osmium_command, expressions)
    with tempfile.TemporaryFile() as stderr:
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=stderr,
            )
        except FileNotFoundError as exc:
            raise OSError(
                f"osmium executable not found: {osmium_command}"
            ) from exc

        try:
            if process.stdout is None:
                raise OSError("osmium did not provide an output stream")
            dataset.merge_xml(process.stdout)
            process.stdout.close()
            return_code = process.wait()
        except BaseException as exc:
            if process.poll() is None:
                process.kill()
            return_code = process.wait()
            stderr.seek(0)
            error_text = stderr.read().decode(
                "utf-8", errors="replace"
            ).strip()
            if return_code and isinstance(exc, Exception):
                detail = f": {error_text}" if error_text else ""
                raise OSError(
                    f"osmium tags-filter failed ({return_code}){detail}"
                ) from exc
            raise
        finally:
            if process.stdout is not None:
                process.stdout.close()

        stderr.seek(0)
        error_text = stderr.read().decode("utf-8", errors="replace").strip()
        if return_code:
            detail = f": {error_text}" if error_text else ""
            raise OSError(f"osmium tags-filter failed ({return_code}){detail}")

    return dataset
