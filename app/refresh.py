from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

from .collector import ReadOnlyCollector
from .reports import safe_slug


class RefreshManager:
    """A shared on-disk status and a process-wide Linux advisory lock."""

    def __init__(self, settings):
        self.settings = settings
        self.lock_path = settings.data_dir / 'refresh.lock'
        self.status_path = settings.data_dir / 'refresh-status.json'

    def _lock(self):
        handle = self.lock_path.open('a+b')
        try:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            handle.close()
            return None
        return handle

    def _write(self, status):
        # The lock serializes writers; replace ensures readers never see partial JSON.
        temporary = self.status_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(status), encoding='utf-8')
        os.replace(temporary, self.status_path)

    def _published(self, run_id):
        if not run_id or safe_slug(run_id) != run_id:
            return None
        try:
            run = self.settings.runs_dir / run_id
            if not (run / 'topology.json').is_file():
                return None
            devices = json.loads((run / 'status.json').read_text(encoding='utf-8'))
            if not isinstance(devices, list) or not any(isinstance(d, dict) and d.get('state') == 'reachable' for d in devices):
                return None
            return {'state': 'completed', 'run_id': run_id, 'devices': devices}
        except (OSError, ValueError, AttributeError):
            return None

    def status(self):
        try:
            status = json.loads(self.status_path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            status = {'state': 'idle'}
        if status.get('state') == 'running':
            lock = self._lock()
            if lock is not None:
                # A process died without finishing. Do not publish over a new job.
                try:
                    status = json.loads(self.status_path.read_text(encoding='utf-8'))
                    if status.get('state') == 'running':
                        status = self._published(status.get('run_id')) or {'state': 'failed', 'error': 'Collection interrupted; retry refresh.'}
                        self._write(status)
                finally:
                    lock.close()
        return status

    def start(self, store, include_tech_support=False):
        lock = self._lock()
        if lock is None:
            return False
        try:
            run_id = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ-') + uuid.uuid4().hex
            self._write({'state': 'running', 'run_id': run_id})
            thread = threading.Thread(target=self._run, args=(store, lock, run_id, include_tech_support), daemon=True)
            thread.start()
        except Exception:
            lock.close()
            raise
        return True

    def _run(self, store, lock, run_id, include_tech_support=False):
        try:
            collector = ReadOnlyCollector(self.settings, store)
            collector.run_id = run_id
            collector.include_tech_support = include_tech_support
            run_id, statuses = collector.collect()
            self._write({'state': 'completed', 'run_id': run_id,
                         'devices': [status.__dict__ for status in statuses]})
        except Exception as exc:
            # Avoid exposing potentially sensitive exception messages.
            self._write(self._published(run_id) or {'state': 'failed', 'error': f'Collection failed ({type(exc).__name__}). Previous map retained.'})
        finally:
            lock.close()
