# Network Map

A loopback-only, read-only Cisco discovery application. It scans only the CIDR explicitly configured in `.env`, tests encrypted primary/secondary credential profiles, collects `show tech-support` from authenticated IOS/IOS-XE devices, writes one Markdown report per device, and exposes an interactive graph where nodes open their report.

## Security model

- `.env` contains **scope only**: CIDR, exclusions, caps, and paths. It contains no credentials or encryption keys.
- Credential profiles are encrypted with Fernet before insertion into `data/credentials.sqlite3` (mode `0600`).
- Set `NETWORK_MAP_FERNET_KEY` only in the service process environment. It is never saved in SQLite, `.env`, reports, or logs.
- SSH host keys are fail-closed. Add a verified host key to `data/known_hosts` before collection; unknown keys are rejected.
- The web app binds to `127.0.0.1` only. It is not designed for LAN exposure.
- Collection is blocked unless an API caller sends the exact confirmation phrase `I AUTHORIZE READ ONLY COLLECTION`.
- At most five devices are contacted concurrently, regardless of `.env` value.

## Setup

```bash
cd /home/hermes/network-map
/home/hermes/.hermes/tools/python-3.14.9+20261021-linux-x64/bin/python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
chmod 600 .env
export NETWORK_MAP_FERNET_KEY="$(.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
.venv/bin/python run.py
```

Visit `http://127.0.0.1:8789`. Add profile credentials through the local UI/API only after confirming the local process has the environment key. The key must be retained in an OS secret manager or provided through the service manager, not copied into a project file.

## Current initial scope

The collector is intentionally IOS/IOS-XE SSH only and runs only `show version` and `show tech-support`, after enable escalation. It does not alter device configuration, CDP/LLDP, SNMP, or switchports. Start with an authorized `/32` pilot.

## GitHub Actions

The repository includes workflows for CodeQL scanning and Linux/Windows build and test jobs. GitHub must have Code Scanning enabled for CodeQL uploads; if using the included advanced CodeQL workflow, do not enable a conflicting default setup. Workflow results are available after the project is pushed to GitHub.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
