import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.collector import ReadOnlyCollector
from app.graph import build_graph


class ReliabilityTests(unittest.TestCase):
    def test_lldp_mixed_incomplete_provenance(self):
        text = '''# A
## Show lldp neighbors detail
```text
Local Intf: Gi1/0/1
Chassis id: 0011.2233.4455
Port id: Gi1/0/2
System Name: B
Management Address:
    IP: 192.0.2.2
------------------------------------------------
Local Intf: Gi1/0/3
Port id: Gi1/0/4
System Name: C
------------------------------------------------
Local Intf: Gi1/0/5
System Name: D
------------------------------------------------
Device ID: E
Interface: Gi1/0/6, Port ID: Gi1/0/7
```
'''
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); (p/'a.md').write_text(text)
            g = build_graph(p, p/'graph.json')
        obs = [e['observations'][0] for e in g['edges']]
        self.assertEqual([(x['neighbor'], x['local_port'], x['remote_port']) for x in obs], [('B','Gi1/0/1','Gi1/0/2'),('C','Gi1/0/3','Gi1/0/4'),('D','Gi1/0/5',''),('E','Gi1/0/6','Gi1/0/7')])
        self.assertEqual(obs[0]['management_ips'], ['192.0.2.2'])
        self.assertEqual(obs[0]['line'], 4)
        self.assertEqual(obs[0]['report_id'], 'a')

    def collector(self, run):
        profile = SimpleNamespace(name='primary', enable_secret=None)
        c = ReadOnlyCollector(None, SimpleNamespace(get=lambda n: profile if n == 'primary' else None))
        c._connect_profile = lambda *a: SimpleNamespace(invoke_shell=lambda **kw: SimpleNamespace(settimeout=lambda x: None), close=lambda: None)
        c._run_command = run
        return c

    def test_paging_denial_stops_collection(self):
        calls = []
        def run(ch, cmd, timeout):
            calls.append(cmd)
            return '% Authorization failed' if cmd == 'terminal length 0' else 'sw#'
        with tempfile.TemporaryDirectory() as tmp:
            status = self.collector(run).collect_device('192.0.2.1', Path(tmp))
        self.assertNotEqual(status.state, 'reachable')
        self.assertNotIn('show version', calls)

    def test_version_denial_preserves_other_evidence(self):
        def run(ch, cmd, timeout):
            if cmd == 'show version': return '% Permission denied'
            if cmd == 'show cdp neighbors detail': return 'Device ID: B\nInterface: Gi1, Port ID: Gi2'
            return 'sw#'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            status = self.collector(run).collect_device('192.0.2.1', p)
            self.assertNotEqual(status.state, 'reachable')
            self.assertEqual(status.commands[0]['outcome'], 'unsupported_or_denied')
            self.assertIn('Device ID: B', next((p/'raw').glob('*.txt')).read_text())

    def test_prompt_requires_learned_exact_frame(self):
        class Channel:
            def __init__(self):
                self._collector_prompt = 'sw#'
                self.parts = [b'show version\r\nline ends >\r\n', b'other#\r\n', b'sw#']
            def send(self, x): pass
            def recv_ready(self): return bool(self.parts)
            def recv(self, n): return self.parts.pop(0)
        c = ReadOnlyCollector(None, None)
        out = c._run_command(Channel(), 'show version', 1)
        self.assertIn('sw#', out)
        self.assertIn('other#', out)

    def test_timeout_retains_partial_bytes_and_stops_commands(self):
        calls = []
        def run(ch, cmd, timeout):
            calls.append(cmd)
            if cmd == 'show version':
                exc = TimeoutError()
                exc.output = 'partial version output'
                raise exc
            return 'sw#'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            status = self.collector(run).collect_device('192.0.2.1', p)
            self.assertEqual(status.commands[0]['outcome'], 'timeout')
            self.assertIn('partial version output', next((p/'raw').glob('*.txt')).read_text())
            self.assertNotIn('show cdp neighbors detail', calls)

if __name__ == '__main__': unittest.main()
