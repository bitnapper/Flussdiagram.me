"""Small cached selection list from Geofabrik's public download catalogue."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .admin_config import REGION

INDEX_URL = 'https://download.geofabrik.de/index-v1.json'
MAX_BYTES = 16 * 1024 * 1024
MAX_AGE = 24 * 60 * 60


def parse_regions(catalogue):
    """Accept both historic and current (duplicated leaf directory) PBF URLs."""
    rows = {}
    for feature in catalogue.get('features', []):
        props = feature.get('properties', {})
        url = urlsplit(props.get('urls', {}).get('pbf', ''))
        suffix = '-latest.osm.pbf'
        if url.scheme != 'https' or url.netloc != 'download.geofabrik.de' or not url.path.endswith(suffix):
            continue
        parts = url.path.lstrip('/')[:-len(suffix)].split('/')
        if len(parts) > 1 and parts[-1] == parts[-2]:
            parts.pop()
        value = '/'.join(parts)
        name = props.get('name')
        if REGION.fullmatch(value) and isinstance(name, str) and name.strip():
            rows[value] = dict(value=value, label=f'{value} — {name}')
    if not rows:
        raise ValueError('Keine nutzbaren Geofabrik-Extrakte im Verzeichnis')
    return sorted(rows.values(), key=lambda row: row['value'])


def fetch_regions():
    request = Request(INDEX_URL, headers={'User-Agent': 'riverfahrplan-admin (https://github.com/bitnapper/osm-river-fahrplan)'})
    with urlopen(request, timeout=15) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Geofabrik-Verzeichnis ist zu groß')
    return parse_regions(json.loads(raw))


class GeofabrikRegions:
    def __init__(self, cache_path, *, fetcher=fetch_regions, clock=time.time):
        self.path = Path(cache_path)
        self.fetcher, self.clock = fetcher, clock
        self.lock = threading.Lock()
        self.cached = None
        self.retry_after = 0

    def listing(self, *, refresh=False):
        with self.lock:
            now = self.clock()
            if self.cached is None:
                try:
                    if self.path.stat().st_size > MAX_BYTES:
                        raise ValueError('Cache zu groß')
                    cache = json.loads(self.path.read_text(encoding='utf-8'))
                    if (not isinstance(cache['fetched_at'], (int, float)) or not cache['regions']
                            or not all(isinstance(row.get('value'), str) and REGION.fullmatch(row['value'])
                                       and isinstance(row.get('label'), str) for row in cache['regions'])):
                        raise ValueError('Ungültiger Cache')
                    self.cached = cache
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    pass
            warning = ''
            fresh = self.cached and 0 <= now - self.cached['fetched_at'] < MAX_AGE
            if refresh or not fresh and now >= self.retry_after:
                try:
                    self.cached = dict(fetched_at=now, regions=self.fetcher())
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                    self.retry_after = now + 60
                    warning = f'Geofabrik-Verzeichnis nicht erreichbar: {exc}. Manuelle Eingabe bleibt möglich.'
                else:
                    try:
                        self.path.parent.mkdir(parents=True, exist_ok=True)
                        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                            temporary = Path(stream.name)
                            try:
                                stream.write(json.dumps(self.cached, ensure_ascii=False).encode('utf-8'))
                                stream.flush()
                                os.replace(temporary, self.path)
                            finally:
                                temporary.unlink(missing_ok=True)
                    except OSError:
                        warning = 'Geofabrik-Auswahl geladen; der lokale Cache konnte nicht gespeichert werden.'
            stale = not self.cached or not 0 <= now - self.cached['fetched_at'] < MAX_AGE
            if stale and not warning:
                warning = 'Geofabrik-Verzeichnis derzeit nicht aktuell. Manuelle Eingabe bleibt möglich.'
            return dict(regions=self.cached['regions'] if self.cached else [], stale=stale,
                        warning=warning, source=INDEX_URL)
