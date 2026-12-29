from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .collector import ReadOnlyCollector
from .credential_store import CredentialProfile, CredentialStore
from .graph import load_graph
from .reports import markdown_to_safe_html, report_path, safe_slug
from .settings import Settings
from .paths import asset_root, state_root

ASSET_ROOT = asset_root()
settings = Settings.load(state_root())
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.runs_dir.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="Network Map", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ASSET_ROOT / "app" / "static"), name="static")


class ProfileInput(BaseModel):
    name: str = Field(pattern="^(primary|secondary)$")
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=4096)
    enable_secret: str = Field(default="", max_length=4096)


class CollectInput(BaseModel):
    confirmation: str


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


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "bind": "loopback-only", "max_concurrent_jobs": settings.max_parallel_jobs}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (ASSET_ROOT / "app" / "templates" / "index.html").read_text(encoding="utf-8")


@app.get("/api/runs")
def runs() -> list[dict]:
    return [{"id": path.name} for path in sorted(settings.runs_dir.iterdir(), reverse=True) if path.is_dir()]


@app.get("/api/runs/{run_id}/graph")
def graph(run_id: str) -> dict:
    directory = run_dir(run_id)
    try:
        if (directory / "topology.json").resolve().parent != directory:
            raise HTTPException(status_code=404, detail="graph not found")
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="graph not found") from exc
    return load_graph(directory)


@app.get("/api/runs/{run_id}/reports/{node_id}")
def report(run_id: str, node_id: str) -> dict:
    content, _ = read_report(run_id, node_id)
    markdown = content.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return {"id": node_id, "markdown": markdown, "html": markdown_to_safe_html(markdown)}


@app.get("/api/runs/{run_id}/reports/{node_id}/download")
def download_report(run_id: str, node_id: str) -> Response:
    content, filename = read_report(run_id, node_id)
    quoted = quote(filename)
    disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != filename else f'attachment; filename="{filename}"'
    return Response(content, media_type="text/markdown", headers={"Content-Disposition": disposition})


@app.post("/api/credentials", status_code=204)
def save_credential(profile: ProfileInput) -> None:
    store = credential_store()
    try:
        store.save(CredentialProfile(**profile.model_dump()))
    finally:
        # Do not retain a reference to the request's secrets beyond this handler.
        del profile


@app.get("/api/credentials")
def list_credentials() -> dict:
    return {"profiles": credential_store().configured_profiles()}


@app.post("/api/collect")
async def collect(request: CollectInput) -> dict:
    if request.confirmation != "I AUTHORIZE READ ONLY COLLECTION":
        raise HTTPException(status_code=400, detail="explicit read-only confirmation is required")
    store = credential_store()
    collector = ReadOnlyCollector(settings, store)
    run_id, statuses = await asyncio.to_thread(collector.collect)
    return {"run_id": run_id, "devices": [status.__dict__ for status in statuses]}
