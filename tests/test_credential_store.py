import tempfile
import unittest
import sqlite3
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

from app.credential_store import CredentialProfile, CredentialStore


class CredentialStoreTests(unittest.TestCase):
    def test_every_database_connection_is_closed(self):
        connections = []
        real_connect = sqlite3.connect

        def tracked_connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            connections.append(conn)
            return conn

        with tempfile.TemporaryDirectory() as temp:
            with patch('app.credential_store.sqlite3.connect', side_effect=tracked_connect):
                store = CredentialStore(Path(temp) / 'credentials.sqlite3', Fernet.generate_key())
                store.save(CredentialProfile('primary', 'user', 'password', 'enable'))
                store.get('primary')
                store.configured_profiles()
                store.raw_payload('primary')
            self.assertEqual(len(connections), 5)
            for conn in connections:
                with self.assertRaises(sqlite3.ProgrammingError):
                    conn.execute('SELECT 1')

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
