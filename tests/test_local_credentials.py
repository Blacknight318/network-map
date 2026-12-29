import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import configure_credentials, main
from app.credential_store import CredentialProfile, CredentialStore


class LocalCredentialsTests(unittest.TestCase):
    def test_web_cannot_write_credentials(self):
        with TestClient(main.app) as client:
            response = client.post('/api/credentials', json={
                'name': 'primary', 'username': 'dummy', 'password': 'dummy'})
        self.assertEqual(response.status_code, 405)

    def test_cli_stores_encrypted_and_rejects_wrong_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = Fernet.generate_key().decode()
            with patch.object(configure_credentials, 'state_root', return_value=root), \
                 patch.object(configure_credentials.sys, 'argv', ['configure', 'primary']), \
                 patch.object(configure_credentials.sys.stdin, 'isatty', return_value=True), \
                 patch('builtins.input', return_value='dummy-user'), \
                 patch.object(configure_credentials.getpass, 'getpass', side_effect=['dummy-password', 'dummy-enable']), \
                 patch.dict(os.environ, {'NETWORK_MAP_FERNET_KEY': key}):
                self.assertEqual(configure_credentials.main(), 0)
            path = root / 'data' / 'credentials.sqlite3'
            store = CredentialStore(path, key)
            self.assertEqual(store.get('primary').password, 'dummy-password')
            self.assertNotIn(b'dummy-password', path.read_bytes())
            with patch.object(configure_credentials, 'state_root', return_value=root), \
                 patch.object(configure_credentials.sys, 'argv', ['configure', 'primary']), \
                 patch.object(configure_credentials.sys.stdin, 'isatty', return_value=True), \
                 patch.dict(os.environ, {'NETWORK_MAP_FERNET_KEY': Fernet.generate_key().decode()}):
                self.assertEqual(configure_credentials.main(), 1)
            self.assertEqual(store.get('primary').password, 'dummy-password')


if __name__ == '__main__':
    unittest.main()
