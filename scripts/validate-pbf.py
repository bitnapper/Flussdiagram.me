"""Validate the entire temporary Geofabrik download before replacing a snapshot."""
from datetime import datetime
import json
import subprocess
import sys


def validate(path, region, previous_sequence, previous_stamp):
    # The temporary filename has no format suffix. Extended mode reads all
    # blocks, including the body after a potentially valid PBF header.
    result = subprocess.run(
        ['osmium', 'fileinfo', '-F', 'pbf', '-e', '--no-crc', '-j', path],
        check=True, stdout=subprocess.PIPE)
    info = json.loads(result.stdout)
    if not info['data']['count']['nodes']:
        raise ValueError('keine OSM-Knoten')
    options = info['header'].get('option', {})
    feed = options.get('osmosis_replication_base_url', '').rstrip('/')
    expected = {f'{scheme}://download.geofabrik.de/{region}{suffix}'
                for scheme in ('https', 'http') for suffix in ('/updates', '-updates')}
    if feed and feed not in expected:
        raise ValueError(f'Replikationsserver passt nicht zu {region}')
    sequence = options.get('osmosis_replication_sequence_number', '')
    if sequence:
        if not sequence.isdecimal():
            raise ValueError('ungültige Replikationssequenz')
        if previous_sequence and int(sequence) < int(previous_sequence):
            raise ValueError(f'ältere Sequenz {sequence} als lokal {previous_sequence}')
    stamp = options.get('osmosis_replication_timestamp')
    if stamp:
        fmt = '%Y-%m-%dT%H:%M:%SZ'
        downloaded = datetime.strptime(stamp, fmt)
        try:
            local = datetime.strptime(previous_stamp, fmt)
        except ValueError:
            local = None
        if local and downloaded < local:
            raise ValueError(f'älterer Datenstand {stamp} als lokal {previous_stamp}')
    if sequence:
        print(f'Geladener Snapshot: Sequenz {sequence}')


if __name__ == '__main__':
    try:
        validate(*sys.argv[1:])
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as error:
        sys.exit(f'Fehler: Ungültiger PBF-Download für {sys.argv[2]} ({error}).')
