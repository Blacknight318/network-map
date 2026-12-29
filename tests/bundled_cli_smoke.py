"""Linux packaged smoke test: python tests/bundled_cli_smoke.py dist/network-map.

Copies the onedir to disposable storage. Only synthetic credentials are used.
"""
import json
import os
from pathlib import Path
import pty
import select
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from cryptography.fernet import Fernet, InvalidToken

source = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp) / 'deployment'
    shutil.copytree(source, root)
    exe = root / 'network-map'
    (root / '.env').write_text('APP_DATA_DIR=custom-data\n')
    (root / '.env').chmod(0o600)
    key = Fernet.generate_key()
    env = dict(os.environ, NETWORK_MAP_FERNET_KEY=key.decode())
    env.pop('PYTHONPATH', None)

    def enroll(profile, values, environment):
        master, slave = pty.openpty()
        p = subprocess.Popen([exe, 'configure-credentials', profile], stdin=slave, stdout=slave, stderr=slave, cwd=temp, env=environment, start_new_session=True)
        os.close(slave)
        transcript = b''
        try:
            for prompt, value in zip((b'Username: ', b'SSH password: ', b'Enable secret (optional): '), values):
                end = time.monotonic() + 30
                while prompt not in transcript:
                    assert time.monotonic() < end, transcript
                    ready, _, _ = select.select([master], [], [], 1)
                    if ready:
                        try: transcript += os.read(master, 4096)
                        except OSError: break
                assert prompt in transcript, transcript
                os.write(master, value.encode() + b'\n')
            p.wait(timeout=30)
            while select.select([master], [], [], .1)[0]:
                try: transcript += os.read(master, 4096)
                except OSError: break
            assert p.returncode == 0, transcript
            assert values[1].encode() not in transcript and values[2].encode() not in transcript
        finally:
            if p.poll() is None: p.kill(); p.wait()
            os.close(master)

    creds = [('primary', ('synthetic_user_one', 'synthetic_pass_one', 'synthetic_enable_one')), ('secondary', ('synthetic_user_two', 'synthetic_pass_two', 'synthetic_enable_two'))]
    for profile, values in creds: enroll(profile, values, env)
    db = root / 'custom-data' / 'credentials.sqlite3'
    assert db.exists() and db.stat().st_mode & 0o777 == 0o600
    blob = db.read_bytes()
    for _, values in creds:
        for value in values: assert value.encode() not in blob
    with sqlite3.connect(db) as conn:
        rows = dict(conn.execute('select name, encrypted_payload from credential_profiles'))
    assert set(rows) == {'primary', 'secondary'}
    for profile, values in creds:
        decoded = json.loads(Fernet(key).decrypt(rows[profile]))
        assert tuple(decoded[k] for k in ('username', 'password', 'enable_secret')) == values
        try: Fernet(Fernet.generate_key()).decrypt(rows[profile])
        except InvalidToken: pass
        else: raise AssertionError('wrong key decrypted record')
    before = db.read_bytes()
    wrong = dict(env, NETWORK_MAP_FERNET_KEY=Fernet.generate_key().decode())
    m, s = pty.openpty()
    p = subprocess.Popen([exe, 'configure-credentials', 'primary'], stdin=s, stdout=s, stderr=s, cwd=temp, env=wrong)
    os.close(s); p.wait(timeout=30)
    result = os.read(m, 4096); os.close(m)
    assert p.returncode != 0 and b'cannot be decrypted' in result and b'Username:' not in result
    assert db.read_bytes() == before
    p = subprocess.run([exe, 'configure-credentials', 'primary'], input=b'', capture_output=True, cwd=temp, env=env, timeout=30)
    assert p.returncode != 0 and b'interactive terminal' in p.stderr
    p = subprocess.run([exe, 'configure-credentials', 'bad'], capture_output=True, cwd=temp, env=env, timeout=30)
    assert p.returncode != 0
    missing = {k:v for k,v in env.items() if k != 'NETWORK_MAP_FERNET_KEY'}
    m, s = pty.openpty()
    p = subprocess.Popen([exe, 'configure-credentials', 'primary'], stdin=s, stdout=s, stderr=s, cwd=temp, env=missing)
    os.close(s); p.wait(timeout=30)
    result = os.read(m, 4096); os.close(m)
    assert p.returncode != 0 and b'NETWORK_MAP_FERNET_KEY is required' in result and b'Username:' not in result
    assert db.read_bytes() == before
    server = subprocess.Popen([exe], cwd=temp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen('http://127.0.0.1:8789/api/credentials', timeout=1) as response:
                    body = json.load(response)
                break
            except (OSError, urllib.error.URLError):
                assert server.poll() is None and time.monotonic() < end
                time.sleep(.1)
        assert body['profiles'] == ['primary', 'secondary'], body
        with urllib.request.urlopen('http://127.0.0.1:8789/', timeout=3) as response: assert response.status == 200
    finally:
        server.terminate(); server.wait(timeout=10)
    server = subprocess.Popen([exe], cwd=temp, env=missing, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 30
        while True:
            try:
                urllib.request.urlopen('http://127.0.0.1:8789/api/credentials', timeout=1)
                raise AssertionError('server accepted missing credential key')
            except urllib.error.HTTPError as exc:
                assert exc.code == 503
                break
            except (OSError, urllib.error.URLError):
                assert server.poll() is None and time.monotonic() < end
                time.sleep(.1)
    finally:
        server.terminate(); server.wait(timeout=10)
    print('PASS: packaged PTY enrollment, ciphertext/decryption, wrong-key refusal, non-TTY, same-root server/UI and missing server key')
