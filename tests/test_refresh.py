import json
import multiprocessing
import os
import threading
import time
from types import SimpleNamespace

from app.collector import DeviceStatus, ReadOnlyCollector
from app.refresh import RefreshManager
from app.settings import Settings


def wait_done(manager):
    for _ in range(200):
        result = manager.status()
        if result['state'] != 'running':
            return result
        time.sleep(.01)
    raise AssertionError('job did not finish')


def attempt_lock(data_dir, queue):
    manager = RefreshManager(SimpleNamespace(data_dir=data_dir))
    lock = manager._lock()
    queue.put(lock is None)
    if lock:
        lock.close()


def crash_after_publication(data_dir, runs):
    manager = RefreshManager(SimpleNamespace(data_dir=data_dir, runs_dir=runs))
    lock = manager._lock()
    assert lock is not None
    manager._write({'state': 'running', 'run_id': 'crash-run'})
    run = runs / 'crash-run'
    run.mkdir()
    (run / 'status.json').write_text(json.dumps([{'ip': '10.0.0.1', 'state': 'reachable'}]))
    (run / 'topology.json').write_text('{}')
    os._exit(23)


def test_background_lock_success_and_failure(tmp_path, monkeypatch):
    manager = RefreshManager(SimpleNamespace(data_dir=tmp_path))
    started, release = threading.Event(), threading.Event()
    def collect(self):
        started.set()
        assert release.wait(5)
        return 'run1', [DeviceStatus('1.2.3.4', 'reachable')]
    monkeypatch.setattr(ReadOnlyCollector, 'collect', collect)
    assert manager.start(None)
    assert started.wait(5)
    assert manager.status()['state'] == 'running'
    assert not manager.start(None)
    queue = multiprocessing.Queue()
    process = multiprocessing.Process(target=attempt_lock, args=(tmp_path, queue))
    process.start()
    assert queue.get(timeout=5) is True
    process.join(5)
    assert process.exitcode == 0
    release.set()
    assert wait_done(manager)['run_id'] == 'run1'
    def fail(self):
        raise ValueError('secret should not leak')
    monkeypatch.setattr(ReadOnlyCollector, 'collect', fail)
    assert manager.start(None)
    status = wait_done(manager)
    assert status['state'] == 'failed' and 'secret' not in status['error']
    assert manager.start(None)
    assert wait_done(manager)['state'] == 'failed'


def test_interrupted_job_recovers(tmp_path):
    manager = RefreshManager(SimpleNamespace(data_dir=tmp_path))
    manager.status_path.write_text(json.dumps({'state': 'running'}))
    assert manager.status()['state'] == 'failed'
    assert json.loads(manager.status_path.read_text())['state'] == 'failed'


def test_failed_collection_not_published(tmp_path, monkeypatch):
    settings = Settings.load(tmp_path)
    settings.runs_dir.mkdir()
    monkeypatch.setattr(ReadOnlyCollector, 'collect_device', lambda self, ip, path: DeviceStatus(ip, 'unreachable'))
    import pytest
    with pytest.raises(RuntimeError):
        ReadOnlyCollector(settings, None).collect()
    assert not list(settings.runs_dir.glob('*/topology.json'))


def test_report_stem_distinguishes_duplicate_names():
    from app.collector import report_stem
    assert report_stem('switch', '10.0.0.1') != report_stem('switch', '10.0.0.2')
    assert report_stem('switch/a', '10.0.0.1') != report_stem('switch-a', '10.0.0.2')


def test_duplicate_hostname_collection_writes_both_reports(tmp_path, monkeypatch):
    profile = SimpleNamespace(name='primary', enable_secret=None)
    store = SimpleNamespace(get=lambda name: profile if name == 'primary' else None)
    channel = SimpleNamespace(settimeout=lambda _: None)
    client = SimpleNamespace(invoke_shell=lambda **kwargs: channel, close=lambda: None)
    collector = ReadOnlyCollector(SimpleNamespace(), store)
    monkeypatch.setattr(collector, '_connect_profile', lambda ip, selected: client)
    monkeypatch.setattr(collector, '_run_command', lambda ch, command, timeout: 'same uptime is 1 day' if command == 'show version' else 'output')
    assert collector.collect_device('10.0.0.1', tmp_path).state == 'reachable'
    assert collector.collect_device('10.0.0.2', tmp_path).state == 'reachable'
    reports = sorted((tmp_path / 'reports').glob('*.md'))
    assert len(reports) == 2
    assert '10.0.0.1' in reports[0].read_text()
    assert '10.0.0.2' in reports[1].read_text()


def test_future_exception_preserves_success(tmp_path, monkeypatch):
    settings = Settings.load(tmp_path)
    settings.runs_dir.mkdir()
    monkeypatch.setattr(type(settings), 'targets', lambda self: ['10.0.0.1', '10.0.0.2'])
    def collect_device(self, ip, run_dir):
        if ip.endswith('2'):
            raise RuntimeError('sensitive text')
        reports = run_dir / 'reports'
        reports.mkdir(exist_ok=True)
        (reports / 'ok.md').write_text('# ok')
        return DeviceStatus(ip, 'reachable')
    monkeypatch.setattr(ReadOnlyCollector, 'collect_device', collect_device)
    run_id, statuses = ReadOnlyCollector(settings, None).collect()
    assert (settings.runs_dir / run_id / 'topology.json').is_file()
    assert [s.state for s in statuses] == ['reachable', 'collection_failed']
    assert statuses[1].detail == 'RuntimeError'


def test_exception_after_publication_reports_completion(tmp_path, monkeypatch):
    runs = tmp_path / 'runs'
    runs.mkdir()
    manager = RefreshManager(SimpleNamespace(data_dir=tmp_path, runs_dir=runs))
    def collect(self):
        run = runs / self.run_id
        run.mkdir()
        (run / 'status.json').write_text(json.dumps([{'ip': '10.0.0.1', 'state': 'reachable'}]))
        (run / 'topology.json').write_text('{}')
        raise RuntimeError('after publish')
    monkeypatch.setattr(ReadOnlyCollector, 'collect', collect)
    assert manager.start(None)
    result = wait_done(manager)
    assert result['state'] == 'completed'
    assert (runs / result['run_id'] / 'topology.json').exists()


def test_recover_published_job(tmp_path):
    runs = tmp_path / 'runs'
    run = runs / 'run1'
    run.mkdir(parents=True)
    (run / 'topology.json').write_text('{}')
    devices = [{'ip': '10.0.0.1', 'state': 'reachable'}]
    (run / 'status.json').write_text(json.dumps(devices))
    manager = RefreshManager(SimpleNamespace(data_dir=tmp_path, runs_dir=runs))
    manager.status_path.write_text(json.dumps({'state': 'running', 'run_id': 'run1'}))
    assert manager.status() == {'state': 'completed', 'run_id': 'run1', 'devices': devices}


def test_process_crash_after_publication(tmp_path):
    runs = tmp_path / 'runs'
    runs.mkdir()
    process = multiprocessing.Process(target=crash_after_publication, args=(tmp_path, runs))
    process.start()
    process.join(5)
    assert process.exitcode == 23
    manager = RefreshManager(SimpleNamespace(data_dir=tmp_path, runs_dir=runs))
    assert manager.status()['state'] == 'completed'
    assert manager.start(None)
    wait_done(manager)
