import tempfile
from dataclasses import replace
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import main
from app.reports import report_path


class PathSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runs = self.root / 'runs'
        self.run = self.runs / 'run-1'
        self.reports = self.run / 'reports'
        self.reports.mkdir(parents=True)
        (self.reports / 'switch-1.md').write_text('# Switch\n', encoding='utf-8')
        self.outside = self.root / 'outside'
        self.outside.mkdir()
        (self.outside / 'switch-1.md').write_text('SECRET', encoding='utf-8')
        self.patcher = patch.object(main, 'settings', replace(main.settings, runs_dir=self.runs))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def make_symlink(self, link, target, *, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'symlink creation unavailable: {exc}')

    def test_legitimate_endpoints_and_missing(self):
        response = self.client.get('/api/runs/run-1/reports/switch-1')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['markdown'], '# Switch\n')
        response = self.client.get('/api/runs/run-1/reports/switch-1/download')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, '# Switch\n')
        self.assertEqual(self.client.get('/api/runs/run-1/reports/missing').status_code, 404)

    def test_invalid_identifiers(self):
        for value in ('../secret', '.', '..', 'x/y', 'x\\y', '/tmp/a', 'a\x00b'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                report_path(self.reports, value)
        self.assertEqual(self.client.get('/api/runs/run-1/reports/%2e%2e%5csecret').status_code, 400)

    def test_report_file_symlink_escape(self):
        (self.reports / 'switch-1.md').unlink()
        self.make_symlink(self.reports / 'switch-1.md', self.outside / 'switch-1.md')
        for suffix in ('', '/download'):
            response = self.client.get('/api/runs/run-1/reports/switch-1' + suffix)
            self.assertNotEqual(response.status_code, 200)
            self.assertNotIn('SECRET', response.text)

    def test_reports_directory_symlink_escape(self):
        (self.reports / 'switch-1.md').unlink()
        self.reports.rmdir()
        self.make_symlink(self.reports, self.outside, directory=True)
        for suffix in ('', '/download'):
            response = self.client.get('/api/runs/run-1/reports/switch-1' + suffix)
            self.assertNotEqual(response.status_code, 200)
            self.assertNotIn('SECRET', response.text)

    def test_run_symlink_escape(self):
        self.make_symlink(self.runs / 'evil', self.outside, directory=True)
        self.assertEqual(self.client.get('/api/runs/evil/graph').status_code, 404)
        self.assertEqual(self.client.get('/api/runs/evil/reports/switch-1').status_code, 404)

    def test_topology_symlink_escape(self):
        (self.outside / 'topology.json').write_text('{"secret": true}', encoding='utf-8')
        self.make_symlink(self.run / 'topology.json', self.outside / 'topology.json')
        response = self.client.get('/api/runs/run-1/graph')
        self.assertNotEqual(response.status_code, 200)
        self.assertNotIn('secret', response.text)
