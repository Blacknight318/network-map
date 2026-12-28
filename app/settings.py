from __future__ import annotations

import ipaddress
import os
import stat
from dataclasses import dataclass
from pathlib import Path

MAX_PARALLEL_JOBS = 5


def _load_dotenv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    if os.name != "nt" and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ValueError(f"{path} must not be group/world accessible")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"invalid .env entry: {line!r}")
        key, value = line.split("=", 1)
        if key in {"NETWORK_MAP_FERNET_KEY", "PASSWORD", "ENABLE_SECRET"}:
            raise ValueError("secrets must not be kept in .env")
        values[key.strip()] = value.strip()
    return values


@dataclass(frozen=True)
class Settings:
    root: Path
    management_cidr: ipaddress.IPv4Network | ipaddress.IPv6Network
    excluded: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
    max_targets: int
    max_parallel_jobs: int
    ssh_port: int
    data_dir: Path
    runs_dir: Path
    known_hosts_file: Path

    @classmethod
    def load(cls, root: Path | None = None) -> "Settings":
        root = (root or Path.cwd()).resolve()
        env = _load_dotenv(root / ".env")
        cidr = ipaddress.ip_network(env.get("MANAGEMENT_CIDR", "127.0.0.1/32"), strict=False)
        excluded = tuple(ipaddress.ip_network(x.strip(), strict=False) for x in env.get("EXCLUDED_CIDRS", "").split(",") if x.strip())
        max_targets = int(env.get("MAX_TARGETS", "16"))
        configured_jobs = int(env.get("MAX_CONCURRENT_JOBS", str(MAX_PARALLEL_JOBS)))
        if max_targets < 1 or max_targets > 4096:
            raise ValueError("MAX_TARGETS must be between 1 and 4096")
        if configured_jobs < 1 or configured_jobs > MAX_PARALLEL_JOBS:
            raise ValueError("MAX_CONCURRENT_JOBS must be between 1 and 5")
        if cidr.num_addresses > max_targets:
            raise ValueError("management CIDR exceeds MAX_TARGETS")
        data_dir = (root / env.get("APP_DATA_DIR", "data")).resolve()
        runs_dir = (root / env.get("RUNS_DIR", "runs")).resolve()
        return cls(root, cidr, excluded, max_targets, configured_jobs, int(env.get("SSH_PORT", "22")), data_dir, runs_dir, (root / env.get("KNOWN_HOSTS_FILE", "data/known_hosts")).resolve())

    def targets(self) -> list[str]:
        values = []
        for host in self.management_cidr.hosts() if self.management_cidr.num_addresses > 2 else self.management_cidr:
            if not any(host in excluded for excluded in self.excluded):
                values.append(str(host))
        if len(values) > self.max_targets:
            raise ValueError("authorized target count exceeds MAX_TARGETS")
        return values
