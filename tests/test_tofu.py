import socket
import concurrent.futures
import os
from unittest.mock import patch
import tempfile
import threading
import unittest
from pathlib import Path

import paramiko
from app.hostkeys import PersistentTOFU


class Server(paramiko.ServerInterface):
    def __init__(self):
        self.passwords = []

    def check_auth_password(self, username, password):
        self.passwords.append(password)
        return paramiko.AUTH_SUCCESSFUL


def attempt(port, server_key, path):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', port))
    listener.listen(1)
    port = listener.getsockname()[1]
    server = Server()
    def serve():
        sock, _ = listener.accept()
        transport = paramiko.Transport(sock)
        transport.add_server_key(server_key)
        try:
            transport.start_server(server=server)
            transport.accept(2)
        except (EOFError, OSError, paramiko.SSHException):
            pass
        finally:
            transport.close()
            listener.close()
    thread = threading.Thread(target=serve)
    thread.start()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(PersistentTOFU(path))
    error = None
    try:
        client.connect('127.0.0.1', port=port, username='test', password='secret', look_for_keys=False, allow_agent=False, timeout=5)
    except Exception as exc:
        error = exc
    finally:
        client.close()
        thread.join(5)
    return port, server.passwords, error


def enroll(args):
    path, hostname, key_bytes = args
    PersistentTOFU(Path(path)).missing_host_key(None, hostname, paramiko.RSAKey(data=key_bytes))


class TOFUTest(unittest.TestCase):
    def test_parallel_processes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'known_hosts'
            key = paramiko.RSAKey.generate(1024)
            args = [(str(p), f'host{i}', key.asbytes()) for i in range(10)]
            with concurrent.futures.ProcessPoolExecutor(max_workers=5) as pool:
                list(pool.map(enroll, args))
            self.assertEqual(len(paramiko.HostKeys(str(p))), 10)

    def test_threads_same_endpoint_race(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'known_hosts'
            keys = [paramiko.RSAKey.generate(1024) for _ in range(5)]
            barrier = threading.Barrier(5)
            def attempt_key(key):
                barrier.wait()
                try:
                    PersistentTOFU(p).missing_host_key(None, 'race', key)
                    return True
                except paramiko.SSHException:
                    return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                results = list(pool.map(attempt_key, keys))
            self.assertEqual(sum(results), 1)
            self.assertEqual(len(paramiko.HostKeys(str(p))), 1)
            self.assertEqual(Path(str(p) + '.audit').read_text().count('CHANGED'), 4)

    def test_existing_contents_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'known_hosts'
            old = paramiko.RSAKey.generate(1024)
            original = f'# retained comment\nold {old.get_name()} {old.get_base64()}\n'
            p.write_text(original)
            PersistentTOFU(p).missing_host_key(None, 'new', paramiko.RSAKey.generate(1024))
            self.assertTrue(p.read_text().startswith(original))
            self.assertEqual(len(paramiko.HostKeys(str(p))), 2)

    def test_write_failure_closed(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'known_hosts'
            with patch('app.hostkeys.os.replace', side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    PersistentTOFU(p).missing_host_key(None, 'host', paramiko.RSAKey.generate(1024))
            self.assertFalse(p.exists())

    def test_handshake_and_changed_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'known_hosts'
            one = paramiko.RSAKey.generate(2048)
            two = paramiko.RSAKey.generate(2048)
            other = paramiko.ECDSAKey.generate()
            port, passwords, error = attempt(0, one, p)
            self.assertIsNone(error)
            self.assertEqual(passwords, ['secret'])
            for key, expected in [(one, True), (two, False), (other, False)]:
                _, passwords, error = attempt(port, key, p)
                self.assertEqual(error is None, expected, str(error))
                self.assertEqual(passwords, ['secret'] if expected else [])
            self.assertIn('CHANGED', Path(str(p) + '.audit').read_text())
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
