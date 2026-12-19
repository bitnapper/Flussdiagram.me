"""Resolve a trusted shell configuration only inside an explicitly started build job."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys

from .admin_config import KEYS, validate_build_settings
from .admin_reports import safe_file


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--job-dir', type=Path, required=True)
    parser.add_argument('--mode', choices=('full', 'incremental'), required=True)
    parser.add_argument('--resolved', action='store_true')
    args = parser.parse_args(argv)
    try:
        root = args.project_root.resolve(strict=True)
        output = args.output.resolve(strict=True)
        directory = args.job_dir.resolve(strict=True)
        if not args.resolved:
            source = safe_file(directory, 'build-source.conf')
            # Preserve the operational cwd and defaults. Export evaluated values
            # to the validation process without parsing stdout or executing twice.
            script = '''set -eu
set -f
set -a
repo_root=$1
cd "$repo_root"
. "$repo_root/scripts/project-config.sh"
exec "$2" -c "$6" --resolved --project-root "$1" --output "$4" --job-dir "$3" --mode "$5"
'''
            bootstrap = ('import sys; sys.path.insert(0, ' + repr(str(Path(__file__).resolve().parents[1]))
                         + '); from flussdiagramme.admin_build import main; sys.exit(main())')
            code = subprocess.call(['sh', '-c', script, 'flussdiagramme-admin-build', str(root),
                sys.executable, str(directory), str(output), args.mode, bootstrap],
                env=dict(os.environ, FLUSSDIAGRAMME_CONFIG=str(source)))
            if code == 0 and not (directory / 'build.conf').is_file():
                raise ValueError('Shell-Konfiguration vorzeitig beendet; Build wurde nicht gestartet')
            return code
        values = {key: os.environ.get(key, '') for key in KEYS}
        validate_build_settings(values, args.mode, root, output)
        values['BUILD_OUTPUT'] = str(output)
        target = directory / 'build.conf'
        with target.open('x', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(''.join(key + '=' + shlex.quote(value) + '\n' for key, value in sorted(values.items())))
        print(f'Build-Konfiguration geprüft: {output} · {values["BUILD_ENGINE"]} · {values["PBF_REGIONS"]}', flush=True)
        command = ['sh', str(root / 'scripts/build.sh')]
        if args.mode == 'incremental':
            command.append('--incremental')
        os.execve('/bin/sh', command, dict(os.environ, FLUSSDIAGRAMME_CONFIG=str(target)))
    except (OSError, ValueError, KeyError) as exc:
        print(f'Fehler: {exc}', flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
