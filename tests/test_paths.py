import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.paths import asset_root, state_root
from app.settings import Settings


class PathTests(unittest.TestCase):
    def test_source_paths_ignore_working_directory(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(asset_root(), root)
        with patch.object(sys, 'frozen', False, create=True):
            self.assertEqual(state_root(), root)

    def test_frozen_state_is_adjacent_to_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with patch.object(sys, 'frozen', True, create=True), patch.object(sys, 'executable', str(root / 'network-map')):
                self.assertEqual(state_root(), root)
                self.assertNotEqual(asset_root(), state_root())
                (root / '.env').write_text('APP_DATA_DIR=custom-data\nRUNS_DIR=custom-runs\n', encoding='utf-8')
                (root / '.env').chmod(0o600)
                settings = Settings.load(state_root())
                self.assertEqual(settings.data_dir, root / 'custom-data')
                self.assertEqual(settings.runs_dir, root / 'custom-runs')
                self.assertEqual(settings.known_hosts_file, root / 'data' / 'known_hosts')


if __name__ == '__main__':
    unittest.main()
