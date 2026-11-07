"""Presentation tests using real native report row shapes; no worker required."""
import copy
import unittest

from riverfahrplan.native_build_output import completion, problems, statistics


class BuildDiagnosticsTests(unittest.TestCase):
    def test_cache_breakdown_is_current_bounded_and_shown_once_in_each_mode(self):
        report = {'live_timings': {'cache_check_seconds': {
            'review': 0.0, 'selection': 1.25, 'fingerprint': 2.5,
            'checkpoint': 3.0, 'artifacts': 4.0, 'unknown': 900.0}}}
        for stats in (False, True):
            text = '\n'.join(completion(report, 20, '/output', stats=stats))
            self.assertEqual(text.count('Cacheprüfung (Unterabschnitte'), 1)
            self.assertIn('Gewässerauswahl: 1.25 s', text)
            self.assertIn('Datei-Hashes und Dateiprüfung: 4.00 s', text)
            self.assertNotIn('900.00', text)
        text = '\n'.join(statistics(report, 20))
        self.assertEqual(text.count('Cacheprüfung (Unterabschnitte'), 1)
        for phases in ({}, {'selection': -1, 'fingerprint': float('nan'), 'artifacts': True}):
            report['live_timings']['cache_check_seconds'] = phases
            self.assertNotIn('Cacheprüfung (Unterabschnitte', '\n'.join(completion(report, 20, '/output')))

    def report(self):
        return {
            'summary': {'requested': 4, 'rendered': 1, 'failed': 1,
                        'deferred': 1, 'review_required': 1},
            'cache': {'rebuilt': 0, 'reused': 1, 'areas_rechecked': 1,
                      'area_models_updated': 0},
            'rivers': [
                {'river_id': 'Q1', 'status': 'ok', 'cache_status': 'reused'},
                {'river_id': 'Q2', 'status': 'error', 'facts': {'name': 'Bach'},
                 'error': {'phase': 'publication', 'message': 'output limit exceeded'}},
                {'river_id': 'Q3', 'name': 'Fluss', 'status': 'deferred',
                 'reason': 'Zuordnung unklar', 'message': 'Zuordnung unklar'},
                {'river_id': 'Q4', 'status': 'review_required',
                 'message': 'OSM-Daten geändert; Zurückstellung erneut prüfen.'},
            ],
        }

    def test_completion_shows_native_errors_reviews_and_area_counters_once(self):
        for stats in (False, True):
            with self.subTest(stats=stats):
                report = self.report()
                before = copy.deepcopy(report)
                result = '\n'.join(completion(report, 2, 'dist-dach', stats=stats))
                self.assertIn('1 erneut geprüft, 0 Modelle aktualisiert', result)
                self.assertIn('Q2 – Bach (Fehler, publication): output limit exceeded', result)
                self.assertIn('Q3 – Fluss (zurückgestellt): Zuordnung unklar', result)
                self.assertIn('Q4 – Q4 (erneut prüfen): OSM-Daten geändert', result)
                self.assertNotIn('Q1 –', result)
                self.assertEqual(result.count('Fehler und zurückgestellte Flüsse:'), 1)
                self.assertEqual(result.count('Gebietsprüfung im Cache:'), 1)
                self.assertEqual(report, before)

    def test_standalone_statistics_includes_diagnostics(self):
        result = '\n'.join(statistics(self.report(), 2))
        self.assertIn('Q2 – Bach', result)
        self.assertIn('1 erneut geprüft, 0 Modelle aktualisiert', result)
        self.assertNotIn('Q2 – Bach', '\n'.join(statistics(self.report(), 2, include_overview=False)))

    def test_old_reports_do_not_invent_area_counts_or_problem_details(self):
        for report in ({}, {'summary': {'failed': 6, 'deferred': 2}},
                       {'cache': {'reused': 7}, 'rivers': [{'status': 'ok'}]}):
            with self.subTest(report=report):
                result = '\n'.join(completion(report, 0, 'out'))
                self.assertNotIn('Gebietsprüfung im Cache:', result)
                self.assertNotIn('Fehler und zurückgestellte Flüsse:', result)

    def test_zero_area_counters_are_reported(self):
        result = '\n'.join(completion({'cache': {'areas_rechecked': 0,
                                                'area_models_updated': 0}}, 0, 'out'))
        self.assertIn('0 erneut geprüft, 0 Modelle aktualisiert', result)

    def test_missing_reason_and_legacy_string_error(self):
        report = {'rivers': [{'river_id': 'Q1', 'status': 'deferred'},
                             {'river_id': 'Q2', 'status': 'error', 'error': 'legacy error'}]}
        result = '\n'.join(problems(report))
        self.assertIn('Q1 – Q1 (zurückgestellt): keine Begründung im Bericht', result)
        self.assertIn('Q2 – Q2 (Fehler): legacy error', result)

    def test_many_problems_are_bounded_and_omission_is_exact(self):
        report = {'rivers': [{'river_id': f'Q{i}', 'status': 'error'} for i in range(25)]}
        lines = list(problems(report))
        self.assertEqual(len(lines), 22)
        self.assertIn('Q19 –', lines[-2])
        self.assertEqual(lines[-1], '  … 5 weitere Einträge; Details in build-report.json.')
        self.assertNotIn('Q20 –', '\n'.join(lines))
        report['rivers'] = report['rivers'][:20]
        self.assertNotIn('weitere Einträge', '\n'.join(problems(report)))

    def test_multiline_and_control_characters_cannot_add_console_records(self):
        report = {'rivers': [{'river_id': 'Q1', 'name': 'Bach\nNAME', 'status': 'error',
                             'error': {'phase': 'phase\tname', 'message': 'failed\n\x1b[31mred\rtext'}}]}
        lines = list(problems(report))
        self.assertEqual(len(lines), 2)
        self.assertIn('Bach NAME (Fehler, phase name)', lines[1])
        self.assertTrue(all(c.isprintable() for c in lines[1]))

    def test_long_problem_text_is_truncated(self):
        report = {'rivers': [{'river_id': 'Q1', 'name': 'N' * 1000, 'status': 'error',
                             'error': {'phase': 'P' * 1000, 'message': 'M' * 10000}}]}
        line = list(problems(report))[1]
        self.assertIn('N' * 119 + '…', line)
        self.assertIn('P' * 79 + '…', line)
        self.assertTrue(line.endswith('M' * 399 + '…'))
        self.assertLess(len(line), 650)


if __name__ == '__main__':
    unittest.main()
