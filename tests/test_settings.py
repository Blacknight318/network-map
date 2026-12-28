import tempfile
import unittest
from pathlib import Path

from app.settings import Settings


class SettingsTests(unittest.TestCase):
    def write_env(self, root: Path, text: str) -> None:
        path = root / '.env'
        path.write_text(text, encoding='utf-8')
        path.chmod(0o600)

    def test_scope_and_parallel_limit(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_env(root, 'MANAGEMENT_CIDR=192.0.2.0/30\nMAX_TARGETS=4\nMAX_CONCURRENT_JOBS=5\n')
            settings = Settings.load(root)
            self.assertEqual(settings.targets(), ['192.0.2.1', '192.0.2.2'])
            self.assertEqual(settings.max_parallel_jobs, 5)

    def test_rejects_more_than_five_parallel_jobs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_env(root, 'MANAGEMENT_CIDR=192.0.2.1/32\nMAX_CONCURRENT_JOBS=6\n')
            with self.assertRaises(ValueError):
                Settings.load(root)

    def test_rejects_secret_in_env(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_env(root, 'NETWORK_MAP_FERNET_KEY=not-allowed\n')
            with self.assertRaises(ValueError):
                Settings.load(root)


if __name__ == '__main__':
    unittest.main()
