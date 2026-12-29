import shutil
import subprocess
from pathlib import Path

import pytest


def test_polling_idle_to_completed():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for the polling smoke test')
    root = Path(__file__).resolve().parents[1]
    subprocess.run([node, 'tests/poll_smoke.js'], cwd=root, check=True, timeout=15)
