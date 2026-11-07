"""Exercise profiler orchestration without perf permissions or a real DACH build."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1]/'scripts/profile-native-cache.py'
FAKE_PERF = '''import json,os,subprocess,sys
from pathlib import Path
args=sys.argv[1:]
with Path(os.environ['FAKE_PERF_CALLS']).open('a') as f:f.write(json.dumps(args)+'\\n')
if args==['--version']:
 print('perf version fixture');sys.exit(0)
if args[0]=='record':
 command=args[args.index('--')+1:]
 probe=command[-2:]==['-c','pass']
 if probe and os.environ.get('FAKE_PREFLIGHT_FAIL'):
  print('Permission denied');sys.exit(13)
 if not os.environ.get('FAKE_NO_DATA'):
  Path(args[args.index('--output')+1]).write_bytes(b'fixture')
 sys.exit(subprocess.run(command).returncode)
if args[0]=='report' and os.environ.get('FAKE_REPORT_FAIL'):
 print('report failed');sys.exit(4)
print('fixture report')
'''
FAKE_BUILD = '''import json,os,sys
from pathlib import Path
Path(os.environ['FAKE_BUILD_MARKER']).write_text(json.dumps({
 'args':sys.argv[1:],'profile':os.environ.get('RIVERFAHRPLAN_NATIVE_PROFILE_CACHE')}))
print('fixture build output')
sys.exit(int(os.environ.get('FAKE_BUILD_EXIT','0')))
'''


class CacheProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.perf = self.executable('perf', FAKE_PERF)
        self.build = self.executable('make', FAKE_BUILD)
        self.executable('cargo', "raise SystemExit('cargo must not be invoked')\n")
        self.output = self.root/'output'
        self.marker = self.root/'build-marker.json'
        self.calls = self.root/'perf-calls.jsonl'
        self.environment = {**os.environ, 'PATH':str(self.root)+os.pathsep+os.environ['PATH'],
                            'FAKE_PERF_CALLS':str(self.calls),
                            'FAKE_BUILD_MARKER':str(self.marker),
                            'RIVERFAHRPLAN_NATIVE_PROFILE_CACHE':'0'}

    def executable(self, name, code):
        path = self.root/name
        path.write_text('#!'+sys.executable+'\n'+code)
        path.chmod(0o755)
        return path

    def run_profile(self, *command, **environment):
        return subprocess.run([sys.executable, str(SCRIPT), '--output', str(self.output),
                               '--perf-command', str(self.perf), *command],
                              env={**self.environment, **environment}, capture_output=True, text=True)

    def metadata(self):
        return json.loads((self.output/'profile.json').read_text())

    def test_default_profiles_incremental_build_with_inherited_call_graphs(self):
        result = self.run_profile()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.marker.read_text()),
                         {'args':['incremental','ARGS=--stats'], 'profile':'1'})
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        records = [c for c in calls if c[0]=='record']
        self.assertEqual(len(records), 2)
        for args in records:
            self.assertIn('--inherit', args)
            self.assertEqual(args[args.index('--event')+1], 'cpu-clock:u')
            self.assertEqual(args[args.index('--call-graph')+1], 'dwarf,8192')
        self.assertEqual(self.metadata()['status'], 'completed')
        self.assertEqual(self.metadata()['reports'],
                         dict.fromkeys(['functions.txt','callers.txt','selection.txt','binaries.txt'], 0))
        self.assertIn('fixture build output', (self.output/'build.log').read_text())

    def test_custom_command_keeps_spaces_and_literal_shell_characters(self):
        arg = 'ARGS=--rust-command path with spaces/$literal;echo x --stats'
        result = self.run_profile('--', str(self.build), 'incremental', arg)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.marker.read_text())['args'], ['incremental',arg])

    def test_denied_preflight_never_starts_build(self):
        result = self.run_profile(FAKE_PREFLIGHT_FAIL='1')
        self.assertEqual(result.returncode, 13)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.metadata()['status'], 'preflight_failed')
        self.assertNotIn('record_exit_code', self.metadata())

    def test_build_failure_is_not_masked_by_successful_reports(self):
        result = self.run_profile(FAKE_BUILD_EXIT='7')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.metadata()['record_exit_code'], 7)
        self.assertEqual(self.metadata()['status'], 'failed')
        self.assertTrue((self.output/'functions.txt').exists())

    def test_report_failure_marks_profile_as_failed(self):
        result = self.run_profile(FAKE_REPORT_FAIL='1')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.metadata()['record_exit_code'], 0)
        self.assertEqual(self.metadata()['reports']['selection.txt'], 4)

    def test_existing_directory_is_never_overwritten(self):
        self.output.mkdir()
        sentinel = self.output/'keep'
        sentinel.write_text('unchanged')
        result = self.run_profile()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(list(self.output.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_text(), 'unchanged')
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.calls.exists())

    def test_missing_perf_does_not_create_output_or_start_build(self):
        self.perf.unlink()
        result = self.run_profile()
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.marker.exists())

    def test_missing_recording_is_not_reported_as_success(self):
        result = self.run_profile(FAKE_NO_DATA='1')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.metadata()['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
