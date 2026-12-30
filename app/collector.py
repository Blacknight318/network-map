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

PROMPT = re.compile(r"(?:^|\n)([^\s\r\n#>]+[>#])[ \t]*\r?$")
DENIED = re.compile(r"^\s*(?:%\s*)?(?:Invalid input|Incomplete command|Ambiguous command|Unknown command|Error\b|Authorization failed|Authorization denied|Command authorization failed|Permission denied|Access denied|Not authorized|Insufficient privileges|You are not authorized)", re.I | re.M)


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
    commands: list | None = None


FOCUSED_COMMANDS = ('show version', 'show cdp neighbors detail', 'show lldp neighbors detail',
                    'show interfaces status', 'show interfaces trunk', 'show mac address-table')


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
                match = PROMPT.search(output)
                known = getattr(channel, '_collector_prompt', None)
                if match and (not known and not command or match.group(1) == known or
                              (known and command == 'enable' and match.group(1) == known[:-1] + '#')):
                    channel._collector_prompt = match.group(1)
                    return output
                if command == 'enable' and re.search(r'(?i)password:\s*$', output):
                    return output
            else:
                time.sleep(0.1)
        exc = TimeoutError('command timed out')
        exc.output = output
        raise exc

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
            if selected.enable_secret:
                enable_output = self._run_command(channel, 'enable', timeout=15)
                if re.search(r'(?i)password:\s*$', enable_output):
                    # Enable can change the prompt suffix from > to #.
                    previous = getattr(channel, '_collector_prompt', '')
                    if previous.endswith('>'):
                        channel._collector_prompt = previous[:-1] + '#'
                    self._run_command(channel, selected.enable_secret, timeout=15)
            # Disable pagination only for this shell; this does not change config.
            paging = self._run_command(channel, 'terminal length 0', timeout=15)
            if DENIED.search(paging) or '--More--' in paging:
                return DeviceStatus(ip, 'collection_failed', selected.name, detail='paging_disable_failed', commands=[{'command': 'terminal length 0', 'outcome': 'unsupported_or_denied', 'duration_seconds': 0}])
            commands = list(FOCUSED_COMMANDS)
            if getattr(self, 'include_tech_support', False):
                commands.append('show tech-support')
            outcomes, evidence = [], []
            broken = False
            for command in commands:
                if broken:
                    outcomes.append({'command': command, 'outcome': 'skipped_after_transport_failure', 'duration_seconds': 0})
                    continue
                started = time.monotonic()
                try:
                    output = self._run_command(channel, command, timeout=600 if command == 'show tech-support' else 45)
                    invalid = bool(DENIED.search(output)) or '--More--' in output
                    outcome = 'unsupported_or_denied' if invalid else 'success'
                    evidence.append((command, output))
                except (TimeoutError, paramiko.SSHException, OSError) as exc:
                    outcome = 'timeout' if isinstance(exc, TimeoutError) else 'transport_error'
                    if getattr(exc, 'output', ''):
                        evidence.append((command, exc.output))
                    broken = True  # Never issue another command on a desynchronized shell.
                outcomes.append({'command': command, 'outcome': outcome, 'duration_seconds': round(time.monotonic() - started, 3)})
            show_version = evidence[0][1] if evidence and evidence[0][0] == 'show version' else ''
            version_ok = bool(show_version and outcomes[0]['outcome'] == 'success' and re.search(r'\buptime is\b', show_version, re.I))
            hostname = hostname_from_show_version(show_version, ip) if version_ok else ip
            report = render_report(management_ip=ip, hostname=hostname, show_version=show_version, run_id=run_dir.name, commands=evidence)
            raw_dir, reports_dir = run_dir / 'raw', run_dir / 'reports'
            raw_dir.mkdir(parents=True, exist_ok=True)
            reports_dir.mkdir(parents=True, exist_ok=True)
            stem = report_stem(hostname or ip, ip)
            (raw_dir / f'{stem}.txt').write_text('\n\n'.join(f'## {name}\n{text}' for name, text in evidence), encoding='utf-8')
            if not version_ok:
                return DeviceStatus(ip, 'authentication_or_command_failed', selected.name, detail='partial_evidence_in_raw', commands=outcomes)
            (reports_dir / f'{stem}.md').write_text(report, encoding='utf-8')
            return DeviceStatus(ip, 'reachable', selected.name, hostname, 'partial' if any(o['outcome'] != 'success' for o in outcomes) else None, outcomes)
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
