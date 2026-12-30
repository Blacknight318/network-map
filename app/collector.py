from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import re
import socket
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import paramiko

from .credential_store import CredentialProfile, CredentialStore
from .graph import build_graph
from .hostkeys import PersistentTOFU
from .reports import hostname_from_show_version, render_report, safe_slug
from .settings import Settings

PROMPT = re.compile(r"(?:^|\n)[^\r\n]*[>#]\s*$")


def report_stem(hostname: str, ip: str) -> str:
    # The address suffix is reversible and unique even when names slug identically.
    return f"{safe_slug(hostname)[:120].rstrip('.-') or 'device'}--{ipaddress.ip_address(ip).packed.hex()}"


@dataclass
class DeviceStatus:
    ip: str
    state: str
    profile: str | None = None
    hostname: str | None = None
    detail: str | None = None


class ReadOnlyCollector:
    """Strict host-key, command-allowlisted IOS/IOS-XE collector."""

    def __init__(self, settings: Settings, credentials: CredentialStore):
        self.settings = settings
        self.credentials = credentials

    def _client(self) -> paramiko.SSHClient:
        client = paramiko.SSHClient()
        # Always call the policy, including for already pinned hosts, so a new
        # algorithm cannot bypass checks and concurrent updates are re-read.
        client.set_missing_host_key_policy(PersistentTOFU(self.settings.known_hosts_file))
        return client

    def _run_command(self, channel: paramiko.Channel, command: str, timeout: int = 180) -> str:
        channel.send(command + "\n")
        deadline = time.monotonic() + timeout
        output = ""
        while time.monotonic() < deadline:
            if channel.recv_ready():
                output += channel.recv(65535).decode("utf-8", "replace")
                if PROMPT.search(output):
                    return output
            else:
                time.sleep(0.1)
        raise TimeoutError(f"command timed out: {command}")

    def _connect_profile(self, ip: str, profile: CredentialProfile) -> paramiko.SSHClient:
        client = self._client()
        try:
            client.connect(ip, port=self.settings.ssh_port, username=profile.username, password=profile.password,
                           look_for_keys=False, allow_agent=False, timeout=10, banner_timeout=10, auth_timeout=10)
            return client
        except BaseException:
            client.close()
            raise

    def collect_device(self, ip: str, run_dir: Path) -> DeviceStatus:
        # Secondary credentials are attempted only on an authentication failure.
        selected: CredentialProfile | None = None
        client: paramiko.SSHClient | None = None
        for name in ("primary", "secondary"):
            profile = self.credentials.get(name)
            if not profile:
                continue
            try:
                client = self._connect_profile(ip, profile)
                selected = profile
                break
            except paramiko.AuthenticationException:
                continue
            except (paramiko.SSHException, socket.timeout, OSError) as exc:
                return DeviceStatus(ip, "unreachable", detail=exc.__class__.__name__)
        if client is None or selected is None:
            return DeviceStatus(ip, "authentication_or_command_failed")
        try:
            channel = client.invoke_shell(width=240, height=1000)
            channel.settimeout(1.0)
            self._run_command(channel, "", timeout=15)
            show_version = self._run_command(channel, "show version", timeout=45)
            hostname = hostname_from_show_version(show_version, ip)
            if selected.enable_secret:
                self._run_command(channel, "enable", timeout=15)
                self._run_command(channel, selected.enable_secret, timeout=15)
            show_tech = self._run_command(channel, "show tech-support", timeout=600)
            report = render_report(management_ip=ip, hostname=hostname, show_version=show_version, show_tech=show_tech, run_id=run_dir.name)
            raw_dir, reports_dir = run_dir / "raw", run_dir / "reports"
            raw_dir.mkdir(parents=True, exist_ok=True)
            reports_dir.mkdir(parents=True, exist_ok=True)
            stem = report_stem(hostname or ip, ip)
            (raw_dir / f"{stem}.txt").write_text(show_tech, encoding="utf-8")
            (reports_dir / f"{stem}.md").write_text(report, encoding="utf-8")
            return DeviceStatus(ip, "reachable", selected.name, hostname)
        except (TimeoutError, paramiko.SSHException, OSError) as exc:
            return DeviceStatus(ip, "collection_failed", selected.name, detail=exc.__class__.__name__)
        finally:
            # Remove decrypted profile references and always close the transport.
            selected = None
            if client is not None:
                client.close()

    def collect(self) -> tuple[str, list[DeviceStatus]]:
        run_id = getattr(self, 'run_id', None) or (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8])
        run_dir = self.settings.runs_dir / run_id
        run_dir.mkdir(parents=True, mode=0o700)
        targets = self.settings.targets()
        statuses: list[DeviceStatus] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.settings.max_parallel_jobs) as pool:
            futures = {pool.submit(self.collect_device, ip, run_dir): ip for ip in targets}
            for future in concurrent.futures.as_completed(futures):
                try:
                    statuses.append(future.result())
                except Exception as exc:
                    statuses.append(DeviceStatus(futures[future], 'collection_failed', detail=type(exc).__name__))
        statuses.sort(key=lambda status: status.ip)
        (run_dir / "status.json").write_text(json.dumps([asdict(status) for status in statuses], indent=2), encoding="utf-8")
        if not any(status.state == "reachable" for status in statuses):
            raise RuntimeError("No devices collected")
        temporary_graph = run_dir / "topology.json.tmp"
        build_graph(run_dir / "reports", temporary_graph)
        temporary_graph.replace(run_dir / "topology.json")
        return run_id, statuses
