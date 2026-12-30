import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((ROOT / '.git').exists(), 'requires a Git checkout')
class SourcePackageTests(unittest.TestCase):
    def test_package_contains_tracked_sources_and_imports_in_isolation(self):
        tracked = subprocess.check_output(
            ['git', 'ls-files', '-z', '--', 'app', 'tests'], cwd=ROOT
        ).decode().split('\0')
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / 'source.zip'
            subprocess.run([sys.executable, str(ROOT / 'tools/package_source.py'), str(archive_path)],
                           cwd=ROOT, check=True)
            with ZipFile(archive_path) as archive:
                names = set(archive.namelist())
                self.assertTrue(set(filter(None, tracked)).issubset(names))
                self.assertIn('app/refresh.py', names)
                self.assertIn('app/hostkeys.py', names)
                extracted = Path(tmp) / 'extracted'
                archive.extractall(extracted)
            # -I ignores PYTHONPATH and the working directory; explicitly add only
            # the extracted package so the checkout cannot mask missing modules.
            code = 'import sys; sys.path.insert(0, sys.argv[1]); import app.main; print(app.main.__file__)'
            result = subprocess.run([sys.executable, '-I', '-c', code, str(extracted)],
                                    cwd=tmp, env=os.environ.copy(),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(Path(result.stdout.strip()).is_relative_to(extracted))
