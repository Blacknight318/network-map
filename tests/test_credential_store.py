import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import Fernet

from app.credential_store import CredentialProfile, CredentialStore


class CredentialStoreTests(unittest.TestCase):
    def test_payload_is_encrypted_and_round_trips(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'credentials.sqlite3'
            key = Fernet.generate_key()
            store = CredentialStore(path, key)
            store.save(CredentialProfile('primary', 'network-admin', 'correct horse battery staple', 'enable-secret'))
            encrypted = store.raw_payload('primary')
            self.assertIsNotNone(encrypted)
            self.assertNotIn(b'correct horse battery staple', encrypted)
            self.assertEqual(store.get('primary').username, 'network-admin')
            with self.assertRaises(RuntimeError):
                CredentialStore(path, Fernet.generate_key()).get('primary')

    def test_only_ordered_profiles_are_allowed(self):
        with tempfile.TemporaryDirectory() as temp:
            store = CredentialStore(Path(temp) / 'credentials.sqlite3', Fernet.generate_key())
            with self.assertRaises(ValueError):
                store.save(CredentialProfile('third', 'user', 'pass', ''))


if __name__ == '__main__':
    unittest.main()
