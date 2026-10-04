#!/usr/bin/env python3
"""Stage, verify and atomically publish a static site via SSH and rsync."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import uuid

# Executes on the SSH host, outside any web-server jail.
REMOTE = r'''
import hashlib,json,os,pathlib,sys
root=pathlib.Path(sys.argv[1]); release=sys.argv[2]; action=sys.argv[3]
if not root.is_absolute() or not release.isalnum(): raise ValueError('Invalid deployment path')
versions=root/'releases'; target=versions/release; lock=root/'upload.lock'; current=root/'current'
if action=='prepare':
    root.mkdir(parents=True,exist_ok=True); versions.mkdir(exist_ok=True)
    lock.mkdir()  # Never steal an existing lock.
    try:
        if current.exists() and not current.is_symlink(): raise ValueError('current must be a symlink')
        previous=str(current.resolve()) if current.is_symlink() else ''
        if previous and (pathlib.Path(previous).parent!=versions.resolve() or not pathlib.Path(previous).is_dir()): raise ValueError('Invalid current release')
        target.mkdir()
        (lock/'owner').write_text(release)
        print(json.dumps({'previous':previous}))
    except BaseException:
        lock.rmdir(); raise
elif action=='publish':
    if (lock/'owner').read_text()!=release: raise ValueError('Lock owner mismatch')
    inventory=json.loads((target/'upload-inventory.json').read_text())
    for name,expected in inventory.items():
        path=target/name
        if not path.resolve().is_relative_to(target.resolve()) or path.is_symlink(): raise ValueError('Unsafe artifact')
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1048576),b''): digest.update(block)
        if digest.hexdigest()!=expected: raise ValueError('Checksum mismatch: '+name)
    temporary=root/('current-'+release)
    temporary.symlink_to('releases/'+release)
    os.replace(temporary,current)
    print('Veröffentlicht: '+release+' ('+str(len(inventory))+' geprüfte Dateien)')
elif action=='unlock':
    if (lock/'owner').read_text()!=release: raise ValueError('Lock owner mismatch')
    (lock/'owner').unlink(); lock.rmdir()
else: raise ValueError('Unknown action')
'''


def checksum(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def inventory(source):
    if not (source / 'web-index.json').is_file() or not (source / 'rivers').is_dir():
        raise ValueError('Buildordner enthält keinen vorbereiteten Build')
    index = json.loads((source / 'web-index.json').read_text())
    if index.get('schema_version') != 1 or not isinstance(index.get('rivers'), list) or not isinstance(index.get('tiles'), list):
        raise ValueError('kein vorbereiteter Web-Index')
    ids = set()
    for row in index['rivers']:
        if not isinstance(row, list) or not row or not isinstance(row[0], str) or not re.fullmatch(r'[QRW][A-Za-z0-9_-]+', row[0]):
            raise ValueError('ungültige Gewässer-ID')
        ids.add(row[0])
    required = {'index.html', 'web-index.json'}
    for rid in ids:
        required.update(f'rivers/{rid}/{name}' for name in ('river.json', f'{rid}.svg', f'{rid}.geojson'))
    for tile in index['tiles']:
        if not isinstance(tile, list) or len(tile) != 3 or not isinstance(tile[2], str) or Path(tile[2]).name != tile[2]:
            raise ValueError('ungültiger Katalogkachelpfad')
        required.add('catalogue-tiles/' + tile[2])
    result = {}
    for directory, dirs, files in os.walk(source, followlinks=False):
        for name in dirs + files:
            if (Path(directory) / name).is_symlink():
                raise ValueError('Symlinks im Buildordner sind nicht erlaubt')
        for name in files:
            path = Path(directory) / name
            relative = path.relative_to(source).as_posix()
            parts = relative.split('/')
            if parts[0] == 'rivers' and (len(parts) < 3 or parts[1] not in ids or name == '.render-state.json'):
                continue
            if relative == 'upload-inventory.json':
                raise ValueError('reservierter Dateiname upload-inventory.json')
            result[relative] = checksum(path)
    missing = required - result.keys()
    if missing:
        raise ValueError('fehlende Builddateien: ' + ', '.join(sorted(missing)[:5]))
    return result


def remote(host, root, release, action):
    command = shlex.join(['python3', '-c', REMOTE, str(root), release, action])
    return subprocess.run(['ssh', host, command], check=True, capture_output=True, text=True).stdout


def deploy(source, host, root, dry_run=False):
    files = inventory(source)  # Validate before any remote mutation.
    if dry_run:
        print(f'Prüfung: {len(files)} Dateien, {len(json.loads((source / "web-index.json").read_text())["rivers"])} Gewässer; keine Übertragung.')
        return
    release = uuid.uuid4().hex
    previous = json.loads(remote(host, root, release, 'prepare'))['previous']
    target = f'{host}:{root}/releases/{release}/'
    try:
        with tempfile.TemporaryDirectory(prefix='river-upload-') as temporary:
            temporary = Path(temporary)
            listing = temporary / 'files.list'
            listing.write_bytes(b''.join(name.encode() + b'\0' for name in sorted(files)))
            record = temporary / 'upload-inventory.json'
            record.write_text(json.dumps(files, sort_keys=True))
            args = ['rsync', '-r', '--checksum', '--stats', '--from0', '--files-from=' + str(listing), '-e', 'ssh']
            if previous:
                args.append('--link-dest=' + previous)
            subprocess.run(args + [str(source) + '/', target], check=True)
            subprocess.run(['rsync', '-r', '-e', 'ssh', str(record), target], check=True)
            print(remote(host, root, release, 'publish'), end='')
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            remote(host, root, release, 'unlock')
        except subprocess.CalledProcessError as error:
            if not failed:
                raise
            print('Warnung: Upload-Sperre konnte nicht entfernt werden: ' + (error.stderr or str(error)), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('dist-harz'))
    parser.add_argument('--host', default='burnus.net')
    parser.add_argument('--root', type=Path, default=Path('/jails/flussdiagramme/usr/local/www-deploy'))
    parser.add_argument('--dry-run', action='store_true', help='lokalen Build prüfen, keine SSH-/rsync-Aufrufe')
    args = parser.parse_args()
    try:
        if not re.fullmatch(r'[A-Za-z0-9_.@-]+', args.host) or args.host.startswith('-') or not args.root.is_absolute() or not re.fullmatch(r'/[A-Za-z0-9_./-]+', str(args.root)) or '..' in args.root.parts:
            raise ValueError('ungültiger SSH-Host oder Deploymentpfad')
        deploy(args.source.resolve(), args.host, args.root, args.dry_run)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print('Fehler: ' + str(error) + ('\n' + error.stderr if isinstance(error, subprocess.CalledProcessError) and error.stderr else ''), file=sys.stderr)
        return error.returncode if isinstance(error, subprocess.CalledProcessError) else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
