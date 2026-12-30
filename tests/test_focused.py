import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

from app.collector import ReadOnlyCollector
from app.mac_search import observations, normalize


class FocusedTests(unittest.TestCase):
    def test_mac_api_aggregates_reports(self):
        from app import main
        topology = {'nodes': [{'label': 'one', 'report_id': 'one'}, {'label': 'two', 'report_id': 'two'}]}
        def fake_report(run_id, report_id):
            vlan = '10' if report_id == 'one' else '20'
            return (f'{vlan} aabb.ccdd.eeff DYNAMIC Gi1/0/1\n'.encode(), report_id)
        with patch.object(main, 'graph', return_value=topology), patch.object(main, 'read_report', side_effect=fake_report):
            response = main.mac_lookup('synthetic-run', 'aabb.ccdd.eeff')
        self.assertEqual([(x['switch'], x['vlan']) for x in response['observations']], [('one', '10'), ('two', '20')])

    def test_mac_observations_preserve_each_location(self):
        text = '# sw\n 10 aabb.ccdd.eeff DYNAMIC Gi1/0/1\n 20 aabb.ccdd.eeff DYNAMIC Po1\n'
        obs = observations(text, 'aa:bb:cc:dd:ee:ff', 'sw')
        self.assertEqual([(o['vlan'], o['ports'], o['line']) for o in obs], [('10', 'Gi1/0/1', 2), ('20', 'Po1', 3)])
        self.assertTrue(all(o['classification'] == 'unknown' for o in obs))
        with self.assertRaises(ValueError): normalize('oops')

    def test_timeout_keeps_evidence_and_stops_shell(self):
        profile = SimpleNamespace(name='primary', enable_secret=None)
        store = SimpleNamespace(get=lambda name: profile if name == 'primary' else None)
        client = SimpleNamespace(invoke_shell=lambda **kw: SimpleNamespace(settimeout=lambda x: None), close=lambda: None)
        collector = ReadOnlyCollector(None, store)
        collector._connect_profile = lambda ip, p: client
        calls = []
        def run(channel, command, timeout):
            calls.append(command)
            if command == 'show version': return 'Cisco IOS\nswitch uptime is 1 day\nswitch#'
            if command == 'show cdp neighbors detail': return '% Invalid input detected\nswitch#'
            if command == 'show lldp neighbors detail': raise TimeoutError()
            return 'switch#'
        collector._run_command = run
        with tempfile.TemporaryDirectory() as tmp:
            status = collector.collect_device('192.0.2.1', Path(tmp))
            self.assertEqual(status.state, 'reachable')
            self.assertEqual(status.detail, 'partial')
            self.assertEqual([x['outcome'] for x in status.commands], ['success', 'unsupported_or_denied', 'timeout', 'skipped_after_transport_failure', 'skipped_after_transport_failure', 'skipped_after_transport_failure'])
            self.assertNotIn('show interfaces status', calls)
            report = next((Path(tmp) / 'reports').glob('*.md')).read_text()
            self.assertIn('switch uptime is', report)
            self.assertIn('Invalid input', report)

if __name__ == '__main__': unittest.main()
