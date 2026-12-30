from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request
from . import overlay
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .refresh import RefreshManager
from .credential_store import CredentialStore
from .graph import load_graph
from .reports import markdown_to_safe_html, report_path, safe_slug
from .settings import Settings
from .paths import asset_root, state_root
from .mac_search import normalize as normalize_mac, observations as mac_observations

ASSET_ROOT = asset_root()
settings = Settings.load(state_root())
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.runs_dir.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="Network Map", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ASSET_ROOT / "app" / "static"), name="static")
refresh_manager = RefreshManager(settings)


class CollectInput(BaseModel):
    confirmation: str
    include_tech_support: bool = False


def credential_store() -> CredentialStore:
    try:
        return CredentialStore.from_environment(settings.data_dir / "credentials.sqlite3")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="credential key is unavailable") from exc


def run_dir(run_id: str) -> Path:
    if not run_id or safe_slug(run_id) != run_id:
        raise HTTPException(status_code=400, detail="invalid run identifier")
    try:
        root = settings.runs_dir.resolve()
        path = (root / run_id).resolve()
        if path.parent != root or not path.is_dir():
            raise HTTPException(status_code=404, detail="run not found")
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    return path


def selected_report(run_id: str, node_id: str) -> Path:
    try:
        return report_path(run_dir(run_id) / "reports", node_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid report identifier") from exc


def read_report(run_id: str, node_id: str) -> tuple[bytes, str]:
    if not run_id or safe_slug(run_id) != run_id:
        raise HTTPException(status_code=400, detail="invalid run identifier")
    if not node_id or safe_slug(node_id) != node_id:
        raise HTTPException(status_code=400, detail="invalid report identifier")
    if sys.platform.startswith("linux"):
        try:
            return read_report_linux(settings.runs_dir, run_id, node_id)
        except OSError as exc:
            raise HTTPException(status_code=404, detail="report not found") from exc

    # Compatibility fallback is not atomic. State directories must be trusted.
    path = selected_report(run_id, node_id)
    try:
        # Avoid opening an obvious non-file (including a FIFO). The subsequent
        # descriptor check is authoritative for the object actually opened.
        if not path.is_file():
            raise FileNotFoundError
        with path.open("rb") as report_file:
            if not stat.S_ISREG(os.fstat(report_file.fileno()).st_mode):
                raise FileNotFoundError
            return report_file.read(), path.name
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="report not found") from exc


def read_report_linux(runs_dir: Path, run_id: str, node_id: str) -> tuple[bytes, str]:
    """Open each component relative to its open parent without following links."""
    if not run_id or safe_slug(run_id) != run_id or not node_id or safe_slug(node_id) != node_id:
        raise ValueError("invalid identifier")
    root = Path(os.path.abspath(runs_dir))
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(root.anchor, directory_flags)
    try:
        for component in (*root.parts[1:], run_id, "reports"):
            next_fd = os.open(component, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        filename = f"{node_id}.md"
        # NONBLOCK prevents a swapped-in FIFO from hanging a worker.
        report_fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(report_fd).st_mode):
                raise FileNotFoundError("not a regular report")
            with os.fdopen(report_fd, "rb") as report_file:
                report_fd = -1
                return report_file.read(), filename
        finally:
            if report_fd != -1:
                os.close(report_fd)
    finally:
        os.close(fd)


def read_graph_linux(runs_dir: Path, run_id: str) -> dict:
    """Read a run's graph through no-follow descriptors, not validated paths."""
    if not run_id or safe_slug(run_id) != run_id:
        raise ValueError('invalid identifier')
    root = Path(os.path.abspath(runs_dir))
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(root.anchor, directory_flags)
    try:
        for component in (*root.parts[1:], run_id):
            next_fd = os.open(component, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        try:
            graph_fd = os.open('topology.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=fd)
        except FileNotFoundError:
            return {'nodes': [], 'edges': []}
        try:
            if not stat.S_ISREG(os.fstat(graph_fd).st_mode):
                raise FileNotFoundError('not a regular graph')
            with os.fdopen(graph_fd, 'r', encoding='utf-8') as graph_file:
                graph_fd = -1
                return json.load(graph_file)
        finally:
            if graph_fd != -1:
                os.close(graph_fd)
    finally:
        os.close(fd)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "bind": "loopback-only", "max_concurrent_jobs": settings.max_parallel_jobs}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (ASSET_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")


@app.get("/api/runs")
def runs() -> list[dict]:
    return [{"id": path.name} for path in sorted(settings.runs_dir.iterdir(), reverse=True) if path.is_dir() and (path / "topology.json").is_file()]


@app.get("/api/runs/{run_id}/graph")
def graph(run_id: str) -> dict:
    if not run_id or safe_slug(run_id) != run_id:
        raise HTTPException(status_code=400, detail="invalid run identifier")
    if sys.platform.startswith("linux"):
        try:
            return read_graph_linux(settings.runs_dir, run_id)
        except OSError as exc:
            raise HTTPException(status_code=404, detail="graph not found") from exc
    directory = run_dir(run_id)
    try:
        if (directory / "topology.json").resolve().parent != directory:
            raise HTTPException(status_code=404, detail="graph not found")
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    return load_graph(directory)


def graph_digest(topology: dict) -> str:
    return hashlib.sha256(json.dumps(topology, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()


@app.get("/api/runs/{run_id}/overlay")
def get_overlay(run_id: str) -> dict:
    if not sys.platform.startswith('linux'):
        raise HTTPException(501, 'editing requires Linux')
    topology = graph(run_id)  # Validate run identifier and existence.
    try:
        with overlay.open_run(settings.runs_dir, run_id) as fd:
            current = overlay.read(fd)
            digest = graph_digest(topology)
            if current['revision'] == 0:
                current['graph_digest'] = digest
            elif current.get('graph_digest') != digest:
                raise HTTPException(409, 'topology changed; manual edits need review')
            return current
    except (OSError, ValueError) as exc:
        raise HTTPException(500, 'overlay unavailable') from exc


@app.put("/api/runs/{run_id}/overlay")
async def put_overlay(run_id: str, request: Request) -> dict:
    if not sys.platform.startswith('linux'):
        raise HTTPException(501, 'editing requires Linux')
    # A non-simple request and strict origin check prevent cross-site writes.
    if urlsplit(str(request.base_url)).hostname not in {'localhost', '127.0.0.1', '::1'} or request.headers.get('origin') != str(request.base_url).rstrip('/') or request.headers.get('x-map-edit') != '1' or request.headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
        raise HTTPException(403, 'same-origin edit required')
    topology = graph(run_id)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > overlay.MAX_BYTES:
            raise HTTPException(413, 'overlay too large')
    try:
        value = json.loads(body)
        overlay.validate(value, topology)
        if value['graph_digest'] != graph_digest(topology):
            raise HTTPException(409, 'topology changed; manual edits need review')
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, 'invalid overlay') from exc
    try:
        with overlay.locked_run(settings.runs_dir, run_id) as fd:
            # Recheck after waiting; external topology writers do not take this lock.
            if value['graph_digest'] != graph_digest(graph(run_id)):
                raise HTTPException(409, 'topology changed; manual edits need review')
            current = overlay.read(fd)
            if value['revision'] != current['revision'] or (current['revision'] and current.get('graph_digest') != value['graph_digest']):
                raise HTTPException(409, 'overlay changed in another session; reload before saving')
            value['revision'] += 1
            overlay.write(fd, value)
            return value
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(500, 'overlay unavailable') from exc


@app.get("/api/runs/{run_id}/reports/{node_id}")
def report(run_id: str, node_id: str) -> dict:
    content, _ = read_report(run_id, node_id)
    markdown = content.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return {"id": node_id, "markdown": markdown, "html": markdown_to_safe_html(markdown)}


@app.get('/api/runs/{run_id}/mac')
def mac_lookup(run_id: str, address: str) -> dict:
    try:
        normalized = normalize_mac(address)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail='invalid MAC address') from exc
    topology = graph(run_id)
    found, missing = [], []
    for node in topology.get('nodes', []):
        report_id = node.get('report_id')
        if not report_id:
            continue
        try:
            content, _ = read_report(run_id, report_id)
        except HTTPException:
            missing.append(report_id)
            continue
        for item in mac_observations(content.decode('utf-8', 'replace'), address, report_id):
            item['switch'] = node.get('label', report_id)
            found.append(item)
    return {'mac': normalized, 'observations': found, 'unreadable_reports': missing,
            'notice': 'Observations are not proof of direct attachment; missing or unsupported tables may be incomplete.'}


@app.get("/api/runs/{run_id}/reports/{node_id}/download")
def download_report(run_id: str, node_id: str) -> Response:
    content, filename = read_report(run_id, node_id)
    quoted = quote(filename)
    disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != filename else f'attachment; filename="{filename}"'
    return Response(content, media_type="text/markdown", headers={"Content-Disposition": disposition})


@app.get("/api/credentials")
def list_credentials() -> dict:
    return {"profiles": credential_store().configured_profiles()}


@app.get("/api/collect/status")
def collect_status() -> dict:
    return refresh_manager.status()


@app.post("/api/collect", status_code=202)
def collect(request: CollectInput) -> dict:
    if request.confirmation != "I AUTHORIZE READ ONLY COLLECTION":
        raise HTTPException(status_code=400, detail="explicit read-only confirmation is required")
    store = credential_store()
    if not refresh_manager.start(store, request.include_tech_support):
        raise HTTPException(status_code=409, detail="collection already running")
    return {"state": "running"}
