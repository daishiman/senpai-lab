"""LCOV個別判定で未測定・基準未達が通過しないことを固定する。"""

import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location('admin_coverage_gate', Path(__file__).resolve().parents[1] / 'test-admin-coverage.py')
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)

SOURCE = 'functions/admin/analytics.js'
LCOV = f'SF:{SOURCE}\nLF:10\nLH:8\nBRF:10\nBRH:8\nend_of_record\n'


class CoverageGateTests(unittest.TestCase):
    def test_both_rates_at_threshold_pass(self):
        summaries, failures = GATE.evaluate(GATE.parse_lcov(LCOV), {SOURCE})
        self.assertEqual(failures, [])
        self.assertEqual(summaries[SOURCE], {'line': 80, 'branch': 80})

    def test_either_rate_below_threshold_fails(self):
        for report in (LCOV.replace('LH:8', 'LH:7'), LCOV.replace('BRH:8', 'BRH:7')):
            _, failures = GATE.evaluate(GATE.parse_lcov(report), {SOURCE})
            self.assertEqual(len(failures), 1)
            self.assertIn('70.00%', failures[0])

    def test_missing_module_and_incomplete_measurement_fail(self):
        _, failures = GATE.evaluate(GATE.parse_lcov(LCOV.replace('BRH:8\n', '')), {SOURCE, 'tools/admin-analytics/future.mjs'})
        self.assertEqual(len(failures), 2)
        self.assertTrue(any('未測定' in failure for failure in failures))
        self.assertTrue(any('測定項目が不足' in failure for failure in failures))

    def test_discovery_includes_runtime_and_omits_test_helpers(self):
        required = GATE.required_files()
        self.assertIn('functions/admin/analytics/[[path]].js', required)
        self.assertIn('functions/api/contact/google-form.js', required)
        self.assertIn('tools/admin-analytics/contact-store.mjs', required)
        self.assertIn('tools/deployment/health-worker.mjs', required)
        self.assertNotIn('tools/deployment/health-worker.test.mjs', required)
        self.assertNotIn('tools/admin-analytics/contact-store.test.mjs', required)
        self.assertNotIn('tools/admin-analytics/browser-fixture.mjs', required)


if __name__ == '__main__':
    unittest.main()
