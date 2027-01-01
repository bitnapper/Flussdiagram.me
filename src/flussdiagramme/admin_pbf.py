"""Resolve a local Geofabrik download and compare replication sequences."""
import re
import stat
from urllib.request import urlopen

import osmium

from .admin_config import REGION, pbf_revision


def local_extract(directory, name, revision):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9-]+-latest\.osm\.pbf', name):
        raise ValueError('Kein Geofabrik-Dateiname')
    path = directory / name
    info = path.lstat()
    if directory.is_symlink() or not stat.S_ISREG(info.st_mode) or pbf_revision(info) != revision:
        raise ValueError('PBF-Datei geändert. Liste neu laden.')
    try:
        with osmium.io.Reader(str(path), osmium.osm.NOTHING) as reader:
            header = reader.header()
            base = header.get('osmosis_replication_base_url')
            sequence = header.get('osmosis_replication_sequence_number')
    except (RuntimeError, ValueError) as exc:
        raise ValueError('PBF-Kopf nicht lesbar') from exc
    # Only use a validated region on the fixed Geofabrik host, never an arbitrary header URL.
    match = re.fullmatch(r'https?://download\.geofabrik\.de/(.+?)(/updates|-updates)/?', base)
    if not match or not REGION.fullmatch(match[1]) or name != match[1].split('/')[-1] + '-latest.osm.pbf':
        raise ValueError('Keine passende Geofabrik-Quelle im PBF-Kopf')
    feed = 'https://download.geofabrik.de/' + match[1] + match[2]
    return match[1], feed, int(sequence) if re.fullmatch('[0-9]{1,18}', sequence) else None


def update_status(directory, name, revision):
    region, feed, local = local_extract(directory, name, revision)
    remote = None
    if local is not None:
        try:
            with urlopen(feed + '/state.txt', timeout=5) as response:
                match = re.search(rb'^sequenceNumber=([0-9]{1,18})\r?$', response.read(8192), re.M)
                if match:
                    remote = int(match[1])
        except OSError:
            pass
    return dict(region=region, local=local, remote=remote)
