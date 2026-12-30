"""Per-run, non-destructive map annotations. Linux only; fail closed elsewhere."""
try:
    import fcntl
except ImportError:  # Editing is unavailable on non-POSIX systems.
    fcntl = None
import json
import math
import os
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

MAX_BYTES = 262144

@contextmanager
def open_run(root, run_id):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    root = Path(os.path.abspath(root))
    fd = os.open(root.anchor, flags)
    try:
        for part in (*root.parts[1:], run_id):
            nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        yield fd
    finally:
        os.close(fd)

@contextmanager
def locked_run(root, run_id):
    with open_run(root, run_id) as fd:
        lock = os.open('.manual-map.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):
                raise OSError('invalid lock')
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield fd
        finally:
            os.close(lock)

def read(fd):
    try:
        f = os.open('manual-map.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
    except FileNotFoundError:
        return {'revision': 0, 'positions': {}, 'labels': {}, 'hidden_edges': [], 'manual_edges': []}
    try:
        if not stat.S_ISREG(os.fstat(f).st_mode):
            raise ValueError('invalid overlay file')
        with os.fdopen(f, 'rb') as stream:
            f = -1
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError('overlay too large')
        return json.loads(data)
    finally:
        if f != -1:
            os.close(f)

def validate(value, graph):
    if not isinstance(value, dict) or set(value) != {'revision', 'graph_digest', 'positions', 'labels', 'hidden_edges', 'manual_edges'}:
        raise ValueError('invalid overlay fields')
    rev = value['revision']
    if type(rev) is not int or not 0 <= rev < 2**53 - 1:
        raise ValueError('invalid revision')
    nodes = {n['id'] for n in graph.get('nodes', [])}
    positions, labels, hidden, manual = (value[k] for k in ('positions', 'labels', 'hidden_edges', 'manual_edges'))
    if not isinstance(positions, dict) or len(positions) > 5000 or not set(positions) <= nodes:
        raise ValueError('invalid positions')
    for p in positions.values():
        if not isinstance(p, dict) or set(p) != {'x', 'y'} or any(type(p[k]) not in (int, float) or abs(p[k]) > 100000 or not math.isfinite(p[k]) for k in ('x', 'y')):
            raise ValueError('invalid coordinate')
    if not isinstance(labels, dict) or len(labels) > 5000 or not set(labels) <= nodes or any(not isinstance(s, str) or not s.strip() or len(s) > 200 for s in labels.values()):
        raise ValueError('invalid labels')
    if not isinstance(hidden, list) or len(hidden) > 10000 or any(type(i) is not int or i < 0 or i >= len(graph.get('edges', [])) for i in hidden) or len(set(hidden)) != len(hidden):
        raise ValueError('invalid hidden edges')
    if not isinstance(manual, list) or len(manual) > 1000:
        raise ValueError('invalid manual edges')
    for e in manual:
        if not isinstance(e, dict) or set(e) != {'source', 'target', 'label'} or not all(isinstance(e[k], str) for k in e) or e['source'] not in nodes or e['target'] not in nodes or e['source'] == e['target'] or len(e['label']) > 200:
            raise ValueError('invalid manual edge')

def write(fd, value):
    data = json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > MAX_BYTES:
        raise ValueError('overlay too large')
    name = '.manual-map-' + secrets.token_hex(16)
    f = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
    try:
        with os.fdopen(f, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, 'manual-map.json', src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass
