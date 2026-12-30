"""Persistent SSH trust on first use; first contact is not authenticated."""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import paramiko

_LOG = logging.getLogger(__name__)
_LOCK = threading.Lock()


def fingerprint(key):
    return 'SHA256:' + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')


def _sync_dir(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _audit(path, message):
    fd = os.open(str(path) + '.audit', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if hasattr(os, 'fchmod'):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as f:
            fd = -1
            f.write(message.replace('\n', ' ') + '\n')
            f.flush()
            os.fsync(f.fileno())
        _sync_dir(path.parent)
    finally:
        if fd != -1:
            os.close(fd)


@contextmanager
def _locked(path):
    # A separate, never-replaced inode serializes processes across atomic replaces.
    with _LOCK:
        fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if hasattr(os, 'fchmod'):
                os.fchmod(fd, 0o600)
            if os.name == 'nt':
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b'0')
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


class PersistentTOFU(paramiko.MissingHostKeyPolicy):
    def __init__(self, path: Path):
        self.path = path

    def missing_host_key(self, client, hostname, key):
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _locked(path):
            keys = paramiko.HostKeys()
            original = ''
            if path.exists():
                keys.load(str(path))
                os.chmod(path, 0o600)
                # Windows _commit (os.fsync) requires a writable handle.
                with path.open('r+', encoding='utf-8', newline='') as f:
                    original = f.read()
                    os.fsync(f.fileno())
                # Also retry a failed directory sync from a previous enrollment.
                _sync_dir(path.parent)
            existing = keys.lookup(hostname)
            if existing:
                # Any pinned key for this endpoint prohibits algorithm changes too.
                if key.get_name() not in existing or existing[key.get_name()] != key:
                    expected = ', '.join(f'{name} {fingerprint(existing[name])}' for name in existing)
                    msg = f'SSH host key CHANGED for {hostname}: presented {key.get_name()} {fingerprint(key)}; pinned {expected}'
                    _audit(path, msg)
                    _LOG.error(msg)
                    raise paramiko.SSHException(msg)
                return
            msg = f'SSH host key first-use enrollment attempted (UNVERIFIED): {hostname} {key.get_name()} {fingerprint(key)}; verify out of band'
            _audit(path, msg)
            keys.add(hostname, key.get_name(), key)
            tmp = None
            try:
                fd, tmp = tempfile.mkstemp(prefix='.known_hosts-', dir=str(path.parent))
                with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                    f.write(original)
                    if original and not original.endswith(('\n', '\r')):
                        f.write('\n')
                    f.write(f'{hostname} {key.get_name()} {key.get_base64()}\n')
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
                tmp = None
                _sync_dir(path.parent)
            finally:
                if tmp is not None:
                    os.unlink(tmp)
            _LOG.warning(msg)
