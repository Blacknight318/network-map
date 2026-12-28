import json
import tempfile
import unittest
from pathlib import Path

from app.graph import build_graph, load_graph
from app.reports import markdown_to_safe_html, report_path


class ReportGraphTests(unittest.TestCase):
    def test_safe_markdown_escapes_hostile_content(self):
        rendered = markdown_to_safe_html('# device\n\n<script>alert(1)</script>\n\n```text\n<img src=x onerror=alert(1)>\n```')
        self.assertIn('&lt;script&gt;', rendered)
        self.assertIn('&lt;img', rendered)
        self.assertNotIn('<script>', rendered)

    def test_graph_and_report_path(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            reports = run / 'reports'
            reports.mkdir()
            (reports / 'switch-a.md').write_text('# switch-a\n\nDevice ID: switch-b\nInterface: Gi1/0/1, Port ID (outgoing port): Gi1/0/2\n', encoding='utf-8')
            graph = build_graph(reports, run / 'topology.json')
            self.assertEqual(len(graph['nodes']), 2)
            self.assertEqual(len(graph['edges']), 1)
            self.assertEqual(load_graph(run), graph)
            self.assertEqual(report_path(reports, 'switch-a').name, 'switch-a.md')
            with self.assertRaises(ValueError):
                report_path(reports, '../../etc/passwd')


if __name__ == '__main__':
    unittest.main()
