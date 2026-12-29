import tempfile
import os
import sys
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
        (self.reports / 'switch-1.md').write_bytes(b'# Switch\n')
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
        self.assertEqual(response.headers['content-disposition'], 'attachment; filename="switch-1.md"')
        self.assertEqual(self.client.get('/api/runs/run-1/reports/missing').status_code, 404)
        self.assertEqual(self.client.get('/api/runs/run-1/reports/missing/download').status_code, 404)

    def test_invalid_identifiers(self):
        for value in ('../secret', '.', '..', 'x/y', 'x\\y', '/tmp/a', 'a\x00b'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                report_path(self.reports, value)
        self.assertEqual(self.client.get('/api/runs/run-1/reports/%2e%2e%5csecret').status_code, 400)
        self.assertEqual(self.client.get('/api/runs/run-1/reports/%2e%2e%5csecret/download').status_code, 400)

    def test_download_preserves_bytes_and_view_replaces_invalid_utf8(self):
        (self.reports / 'switch-1.md').write_bytes(b'raw\xff\r\n')
        base = '/api/runs/run-1/reports/switch-1'
        self.assertEqual(self.client.get(base + '/download').content, b'raw\xff\r\n')
        self.assertEqual(self.client.get(base).json()['markdown'], 'raw\ufffd\n')

    def test_directory_and_dangling_link_not_served(self):
        (self.reports / 'switch-1.md').unlink()
        (self.reports / 'switch-1.md').mkdir()
        base = '/api/runs/run-1/reports/switch-1'
        for suffix in ('', '/download'):
            self.assertEqual(self.client.get(base + suffix).status_code, 404)
        (self.reports / 'switch-1.md').rmdir()
        self.make_symlink(self.reports / 'switch-1.md', self.outside / 'missing.md')
        for suffix in ('', '/download'):
            self.assertNotEqual(self.client.get(base + suffix).status_code, 200)

    def test_report_file_symlink_escape(self):
        (self.reports / 'switch-1.md').unlink()
        self.make_symlink(self.reports / 'switch-1.md', self.outside / 'switch-1.md')
        for suffix in ('', '/download'):
            response = self.client.get('/api/runs/run-1/reports/switch-1' + suffix)
            self.assertNotEqual(response.status_code, 200)
            self.assertNotIn('SECRET', response.text)

    def test_report_file_symlink_to_other_in_tree_file(self):
        (self.reports / 'switch-1.md').unlink()
        (self.reports / 'other.md').write_text('other report', encoding='utf-8')
        self.make_symlink(self.reports / 'switch-1.md', self.reports / 'other.md')
        for suffix in ('', '/download'):
            response = self.client.get('/api/runs/run-1/reports/switch-1' + suffix)
            if sys.platform.startswith('linux'):
                self.assertEqual(response.status_code, 404)
            else:
                self.assertEqual(response.status_code, 200)
                self.assertIn('other report', response.text)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor-relative protection')
    def test_fifo_is_rejected_without_blocking(self):
        (self.reports / 'switch-1.md').unlink()
        os.mkfifo(self.reports / 'switch-1.md')
        for suffix in ('', '/download'):
            self.assertEqual(self.client.get('/api/runs/run-1/reports/switch-1' + suffix).status_code, 404)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor-relative protection')
    def test_component_swaps_are_not_followed(self):
        # Swap immediately before the relevant open, after all prior opens.
        real_open = os.open
        for component in ('runs', 'run-1', 'reports', 'switch-1.md'):
            for suffix in ('', '/download'):
                with self.subTest(component=component, suffix=suffix):
                    target = {'runs': self.runs, 'run-1': self.run,
                              'reports': self.reports, 'switch-1.md': self.reports / 'switch-1.md'}[component]
                    backup = target.with_name(target.name + '.saved')
                    outside = self.outside / 'switch-1.md' if component.endswith('.md') else self.outside
                    swapped = False
                    def racing_open(path, flags, *args, **kwargs):
                        nonlocal swapped
                        if path == component and not swapped:
                            swapped = True
                            target.rename(backup)
                            target.symlink_to(outside, target_is_directory=not component.endswith('.md'))
                        return real_open(path, flags, *args, **kwargs)
                    try:
                        with patch('app.main.os.open', side_effect=racing_open):
                            response = self.client.get('/api/runs/run-1/reports/switch-1' + suffix)
                        self.assertTrue(swapped)
                        self.assertEqual(response.status_code, 404)
                        self.assertNotIn('SECRET', response.text)
                    finally:
                        if swapped:
                            target.unlink()
                            backup.rename(target)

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

    def test_graph_present_missing_and_invalid_identifier(self):
        self.assertEqual(self.client.get('/api/runs/run-1/graph').json(), {'nodes': [], 'edges': []})
        (self.run / 'topology.json').write_text('{"nodes": [{"id": "ok"}], "edges": []}', encoding='utf-8')
        self.assertEqual(self.client.get('/api/runs/run-1/graph').json()['nodes'][0]['id'], 'ok')
        self.assertEqual(self.client.get('/api/runs/%2e%2e%5csecret/graph').status_code, 400)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor-relative protection')
    def test_graph_rejects_in_tree_symlink(self):
        (self.run / 'other.json').write_text('{"nodes": [], "edges": []}')
        self.make_symlink(self.run / 'topology.json', self.run / 'other.json')
        self.assertEqual(self.client.get('/api/runs/run-1/graph').status_code, 404)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor-relative protection')
    def test_graph_open_directory_stays_pinned_after_rename(self):
        topology = self.run / 'topology.json'
        topology.write_text('{"nodes": [{"id": "original"}], "edges": []}')
        (self.outside / 'topology.json').write_text('{"secret": true}')
        backup = self.runs / 'saved-run'
        real_open = os.open
        swapped = False
        def racing_open(path, flags, *args, **kwargs):
            nonlocal swapped
            if path == 'topology.json' and not swapped:
                swapped = True
                self.run.rename(backup)
                self.run.symlink_to(self.outside, target_is_directory=True)
            return real_open(path, flags, *args, **kwargs)
        try:
            with patch('app.main.os.open', side_effect=racing_open):
                response = self.client.get('/api/runs/run-1/graph')
            self.assertTrue(swapped)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['nodes'][0]['id'], 'original')
            self.assertNotIn('secret', response.text)
        finally:
            if swapped:
                self.run.unlink()
                backup.rename(self.run)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux descriptor-relative protection')
    def test_graph_symlink_fifo_and_component_swaps(self):
        topology = self.run / 'topology.json'
        outside_topology = self.outside / 'topology.json'
        outside_topology.write_text('{"secret": true}', encoding='utf-8')
        self.make_symlink(topology, outside_topology)
        self.assertEqual(self.client.get('/api/runs/run-1/graph').status_code, 404)
        topology.unlink()
        os.mkfifo(topology)
        self.assertEqual(self.client.get('/api/runs/run-1/graph').status_code, 404)
        topology.unlink()
        topology.write_text('{"nodes": [], "edges": []}', encoding='utf-8')
        real_open = os.open
        for component in ('runs', 'run-1', 'topology.json'):
            with self.subTest(component=component):
                target = {'runs': self.runs, 'run-1': self.run, 'topology.json': topology}[component]
                backup = target.with_name(target.name + '.saved')
                outside = outside_topology if component == 'topology.json' else self.outside
                swapped = False
                def racing_open(path, flags, *args, **kwargs):
                    nonlocal swapped
                    if path == component and not swapped:
                        swapped = True
                        target.rename(backup)
                        target.symlink_to(outside, target_is_directory=component != 'topology.json')
                    return real_open(path, flags, *args, **kwargs)
                try:
                    with patch('app.main.os.open', side_effect=racing_open):
                        response = self.client.get('/api/runs/run-1/graph')
                    self.assertTrue(swapped)
                    self.assertEqual(response.status_code, 404)
                    self.assertNotIn('secret', response.text)
                finally:
                    if swapped:
                        target.unlink()
                        backup.rename(target)
