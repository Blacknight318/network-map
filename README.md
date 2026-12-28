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

## Native one-folder bundles

Build on the target OS and architecture (PyInstaller is not a cross-compiler). A supported Python installation and internet access to install the build dependencies are required. From the project root, use a fresh environment:

Linux:

```sh
python3 -m venv .venv-build
.venv-build/bin/python -m pip install -r requirements-build.txt
.venv-build/bin/python -m unittest discover -s tests -v
.venv-build/bin/python -m PyInstaller --clean --noconfirm network-map.spec
./dist/network-map/network-map
```

Windows PowerShell (build and run on Windows):

```powershell
py -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv-build\Scripts\python.exe -m unittest discover -s tests -v
.\.venv-build\Scripts\python.exe -m PyInstaller --clean --noconfirm network-map.spec
.\dist\network-map\network-map.exe
```

Distribute the entire `dist/network-map` directory, not just the executable. Extract it to a private, writable directory, run the executable, and visit `http://127.0.0.1:8789`; leave its console open and use Ctrl+C to stop it. The executable contains its Python runtime, so end users do not need Python installed. Linux binaries depend on system compatibility (including glibc); build on an appropriately old compatible Linux baseline. Windows packaging instructions have not been tested here.

Bundled templates and static assets are read from the internal application directory; writable state is **next to the executable**, regardless of the launch working directory. Copy `.env.example` from the source tree to `.env` there and edit the authorized scope; on Unix use `chmod 600 .env`. Without `.env`, the scope defaults to `127.0.0.1/32`. Relative paths in `.env` resolve against the executable directory (absolute paths are also supported). Default state is `data/` (including `credentials.sqlite3` and verified `known_hosts`) and `runs/`. Configure appropriate OS permissions, particularly on Windows where Unix mode checks do not apply. Supply `NETWORK_MAP_FERNET_KEY` in the launch process environment using a secure secret manager; do not bundle it or put it in `.env`. Treat reports, credentials database, and host keys as sensitive. Before upgrading or rebuilding, back up and preserve `.env`, `data/` and `runs/`; PyInstaller's `--noconfirm` can replace the distribution directory. Never distribute a populated state directory as a clean build.

## Current initial scope

The collector is intentionally IOS/IOS-XE SSH only and runs only `show version` and `show tech-support`, after enable escalation. It does not alter device configuration, CDP/LLDP, SNMP, or switchports. Start with an authorized `/32` pilot.

## GitHub Actions

The repository includes workflows for CodeQL scanning and Linux/Windows build and test jobs. GitHub must have Code Scanning enabled for CodeQL uploads; if using the included advanced CodeQL workflow, do not enable a conflicting default setup. Workflow results are available after the project is pushed to GitHub.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
