import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import paramiko
from cryptography.fernet import Fernet
from app.credential_store import CredentialProfile, CredentialStore


class SSHServer(paramiko.ServerInterface):
    def __init__(self):
        self.passwords = []
        self.shell = threading.Event()
    def check_auth_password(self, username, password):
        self.passwords.append(password)
        return paramiko.AUTH_SUCCESSFUL
    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED
    def check_channel_pty_request(self, *args):
        return True
    def check_channel_shell_request(self, channel):
        self.shell.set()
        return True


def ssh_once(listener, key, observed):
    sock, _ = listener.accept()
    transport = paramiko.Transport(sock)
    transport.add_server_key(key)
    server = SSHServer()
    observed.append(server)
    try:
        transport.start_server(server=server)
        channel = transport.accept(10)
        if channel and server.shell.wait(5):
            channel.send(b'router#')
            buf = b''
            while True:
                data = channel.recv(4096)
                if not data:
                    break
                buf += data
                while b'\n' in buf:
                    line, buf = buf.split(b'\n', 1)
                    channel.send(b'Cisco IOS Software\r\nrouter uptime is 1 day\r\nrouter#')
    except (EOFError, OSError, paramiko.SSHException):
        pass
    finally:
        transport.close()


def get_json(path, body=None):
    request = urllib.request.Request('http://127.0.0.1:8789' + path, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp) / 'network-map'
    shutil.copytree('/work/verified/network-map', root)
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', 0))
    listener.listen(5)
    port = listener.getsockname()[1]
    (root / '.env').write_text(f'MANAGEMENT_CIDR=127.0.0.1/32\nMAX_TARGETS=1\nSSH_PORT={port}\n')
    (root / '.env').chmod(0o600)
    fernet = Fernet.generate_key()
    store = CredentialStore(root / 'data' / 'credentials.sqlite3', fernet)
    store.save(CredentialProfile('primary', 'synthetic', 'test-only-password', ''))
    env = dict(os.environ, NETWORK_MAP_FERNET_KEY=fernet.decode())
    proc = subprocess.Popen([str(root / 'network-map')], cwd='/tmp', env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                assert get_json('/health')['status'] == 'ok'
                break
            except OSError:
                if proc.poll() is not None:
                    raise RuntimeError('packaged server exited')
                time.sleep(.1)
        else:
            raise RuntimeError('packaged server did not start')
        original = paramiko.RSAKey.generate(2048)
        cases = [(original, True), (original, True), (paramiko.RSAKey.generate(2048), False), (paramiko.ECDSAKey.generate(), False)]
        for key, allowed in cases:
            observed = []
            thread = threading.Thread(target=ssh_once, args=(listener, key, observed))
            thread.start()
            assert get_json('/api/collect', {'confirmation': 'I AUTHORIZE READ ONLY COLLECTION'})['state'] == 'running'
            for _ in range(200):
                status = get_json('/api/collect/status')
                if status['state'] != 'running':
                    break
                time.sleep(.1)
            thread.join(10)
            assert not thread.is_alive()
            assert observed and bool(observed[0].passwords) == allowed, (status, observed[0].passwords)
            assert status['state'] == ('completed' if allowed else 'failed'), status
        audit = (root / 'data' / 'known_hosts.audit').read_text()
        assert 'UNVERIFIED' in audit and audit.count('CHANGED') == 2
        print('PASS actual packaged HTTP collector: first/repeat accepted; changed RSA/ECDSA rejected before password; persistent audit verified')
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        listener.close()
