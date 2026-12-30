import tempfile
import unittest
from pathlib import Path
from app.graph import build_graph


def report(name, ip, body=''):
    return f'# {name}\n- **Management IP:** `{ip}`\n{body}'


def entry(name, local='', remote='', ip=None):
    return f'Device ID: {name}\n' + (f' IP address: {ip}\n' if ip else '') + (f'Interface: {local}, Port ID: {remote}\n' if local or remote else '') + '----------------\n'


class ReconciliationTests(unittest.TestCase):
    def test_identity_and_link_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d); r = p / 'reports'; r.mkdir()
            a = entry('b', 'GigabitEthernet1', 'Gi2', '192.0.2.2')
            a += entry('b', 'Gi3', 'Gi4', '192.0.2.2')
            a += entry('b', 'Gi5', 'Gi6', '192.0.2.2')
            a += entry('b', ip='192.0.2.2')
            a += entry('dup', 'x', 'y')
            a += entry('b', 'x', 'y', '192.0.2.3')
            a += entry('unknown', 'x', 'y')
            a += entry('alias', 'x', 'y', '192.0.2.3')
            a += entry('192.0.2.3', 'x', 'z')
            (r/'a.md').write_text(report('a.example', '192.0.2.1', a))
            b = entry('a', 'GigabitEthernet2', 'Gi1', '192.0.2.1')
            b += entry('a.example', 'Gi4', 'Gi3', '192.0.2.1')
            b += entry('a', 'Gi7', 'Gi5', '192.0.2.1')
            (r/'b.md').write_text(report('b.example', '192.0.2.2', b))
            (r/'c.md').write_text(report('dup', '192.0.2.3'))
            (r/'d.md').write_text(report('dup', '192.0.2.4'))
            g = build_graph(r, p/'topology.json')
            self.assertEqual(len(g['edges']), 10)
            self.assertEqual(sum(len(e['observations']) for e in g['edges']), 12)
            self.assertEqual(sum(len(e['observations']) == 2 for e in g['edges']), 2)
            self.assertEqual(sum(n.get('resolution') == 'unresolved' for n in g['nodes']), 2)
            self.assertEqual(sum(n.get('resolution') == 'neighbor-only' for n in g['nodes']), 1)
            self.assertTrue(any(e['target'] == 'c' and e['observations'][0]['neighbor'] == 'alias' for e in g['edges']))
            self.assertTrue(any(e['target'] == 'c' and e['observations'][0]['neighbor'] == '192.0.2.3' for e in g['edges']))
            self.assertTrue(any(e['label'] == '? ↔ ?' for e in g['edges']))
            self.assertTrue(all(o['line'] > 0 and o['report_id'] for e in g['edges'] for o in e['observations']))

    def test_fqdns_with_same_short_name_do_not_alias(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); r=p/'r'; r.mkdir()
            (r/'a.md').write_text(report('a', '192.0.2.1', entry('b.other', 'x', 'y')))
            (r/'b.md').write_text(report('b.example', '192.0.2.2'))
            g=build_graph(r,p/'topology.json')
            self.assertNotEqual(g['edges'][0]['target'], 'b')
