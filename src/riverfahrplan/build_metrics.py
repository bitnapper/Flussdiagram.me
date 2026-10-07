"""Small build summary plus lossless compressed per-river measurements."""
import gzip
import json
from pathlib import Path
import tempfile


def _add_times(total, values):
    for key, value in values.items():
        if isinstance(value, dict):
            _add_times(total.setdefault(key, {}), value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            total[key] = total.get(key, 0.0) + value


def write_build_metrics(output_dir, metrics):
    output_dir = Path(output_dir)
    rivers = metrics['rivers']
    totals = {}
    for river in rivers:
        _add_times(totals, {key: river[key] for key in (
            'preparation_seconds', 'render_seconds', 'seconds',
            'preparation_phase_seconds', 'phase_seconds') if key in river})
    selected = sorted(rivers, key=lambda r: (-r['seconds'], r['wikidata_id']))[:100]
    identities = {r['wikidata_id'] for r in selected}
    summary = {**metrics, 'schema_version': 2,
               'river_count': len(rivers), 'river_limit': 100,
               'details_file': 'build-metrics-details.json.gz',
               'river_time_totals': totals,
               'rivers': [r for r in rivers if r['wikidata_id'] in identities]}
    # Each file is promoted only after it is fully written. Write details first.
    for name, value, compressed in (
        ('build-metrics-details.json.gz', metrics, True),
        ('build-metrics.json', summary, False),
    ):
        with tempfile.NamedTemporaryFile(dir=output_dir, delete=False) as temporary:
            path = Path(temporary.name)
        try:
            opener = gzip.open if compressed else open
            with opener(path, 'wt', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=False,
                          separators=(',', ':') if compressed else None,
                          indent=None if compressed else 2, allow_nan=False)
                stream.write('\n')
            path.replace(output_dir / name)
        finally:
            path.unlink(missing_ok=True)
    return output_dir / 'build-metrics.json'
