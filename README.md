# Network Map

A loopback-only, read-only Cisco discovery application. It scans only the CIDR explicitly configured in `.env`, tests encrypted primary/secondary credential profiles, collects `show tech-support` from authenticated IOS/IOS-XE devices, writes one Markdown report per device, and exposes an interactive graph where nodes open their report.

## Security model

- `.env` contains **scope only**: CIDR, exclusions, caps, and paths. It contains no credentials or encryption keys.
- Credential profiles are encrypted with Fernet before insertion into `data/credentials.sqlite3` (mode `0600`).
- Set `NETWORK_MAP_FERNET_KEY` only in the service process environment. It is never saved in SQLite, `.env`, reports, or logs.
- SSH automatically trusts an unknown host key on first contact, **before authentication**. This is unverified and an attacker on the first connection can receive credentials. Verify fingerprints out of band. Pinned keys are stored in `data/known_hosts`; changed keys, including a different algorithm, are rejected. Review `data/known_hosts.audit` for unverified enrollments and changed-key warnings. Stop collectors before manually correcting a verified key.
- The web app binds to `127.0.0.1` only. It is not designed for LAN exposure.
- Collection is blocked unless an API caller sends the exact confirmation phrase `I AUTHORIZE READ ONLY COLLECTION`.
- At most five devices are contacted concurrently, regardless of `.env` value.

On Linux, report and graph retrieval open each directory component without following symlinks and read only regular files through the opened descriptor; report and graph symlinks are rejected, including links to other in-tree files. On Windows and other platforms, the compatibility path checks are not race-resistant: protect state directories from modification by untrusted users. On all platforms, use a private, trusted state directory and protect its ancestors and report and graph files from untrusted modification (including hard links, mount changes, and in-place writes); descriptor-based traversal does not prevent these attacks. A configured runs path is resolved at startup, and its resolved components must not subsequently be replaced by symlinks.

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

Visit `http://127.0.0.1:8789`. Configure credentials on the host using the interactive command `.venv/bin/python -m app.configure_credentials primary` (or `secondary`) with the same environment key as the service. The web interface cannot set credentials. The key must be retained in an OS secret manager or provided through the service manager, not copied into a project file. See [deployment security](DEPLOYMENT-SECURITY.md) before any network exposure. The native bundle also supports credential enrollment as described below.

Refresh asks for authorization and starts collection in the background. A shared lock in the configured data directory prevents simultaneous collections from server processes using that directory. The previous map remains available if collection fails or no device is reachable; partial collections are published with a warning. After an interrupted process, status recovery recognizes an already published run; otherwise it reports interruption and refresh can retry. This relies on intact status files and a trusted local filesystem, not power-loss durability. Device report names include the management IP to avoid hostname collisions. Neighbor names matching multiple collected devices remain unresolved neighbor nodes. The device worker limit remains configurable up to five.

API clients must send the existing confirmation phrase to `POST /api/collect`; it now returns HTTP 202 when started or 409 if another job holds the lock. Poll `GET /api/collect/status` for `running`, `completed` (with `run_id` and per-device results), or `failed`. All processes must share the same data directory on a filesystem supporting advisory locks.

## Potential port conflicts

The map checks saved schema-v2 observation records across the entire run, including when filters hide devices. It warns when one report-backed device/port has multiple distinct complete peer/port claims and shows report IDs and line numbers. This is advisory: shared media, logical interfaces and LAG, stale or one-sided observations, duplicate identities, and parser limitations can produce multiple claims; none are discarded or identified as the correct cable. Unknown ports are skipped; unresolved and neighbor-only identities may refer to the same device, so this is not an exhaustive physical-cabling check. Older graphs without observation provenance cannot be checked and are marked accordingly. Existing graphs are not rewritten or re-parsed. Newly collected graphs normalize TwentyFiveGigE/Twe and Port-channel/Po when pairing reciprocal records.

## Reading a map

The map displays all saved nodes and relationships at once using a local force layout. Drag a node to reposition it; drag the background to pan, use the mouse wheel to zoom, or use Fit map. Search matches device names; connected and unlinked filters classify devices by whether the saved graph has any observed link. Filters combine with neighbor focus, so clear them to broaden the view. Select a node with the mouse or keyboard, then use Focus selected and Expand neighbors to reveal successive hops, or Exit focus to return. Reset view clears filters, selection, and focus and recomputes the layout. Select a collected device and choose Open report for a dismissible dialog with Markdown download. Relationships are observations, not verified cabling. Layout positions are temporary and are not saved.

Existing runs remain available without recollection when their configured `runs/` directory is preserved. Their saved `topology.json` is displayed unchanged: the newer CDP record-boundary parser applies only when building a new graph, and does not correct old graphs. Review old relationships against the preserved raw reports. New graphs reconcile CDP detail records with unique collected management IPs or hostnames, retain conflicts as unresolved, and pair reciprocal observations only when both collected endpoints and ports agree. Separate link records preserve parallel, contradictory and incomplete observations; each retains its report and line provenance. Counts distinguish link records from observations. Neighbor-only and unresolved counts are observation-local nodes, not deduplicated unique physical devices. Names alone do not prove identity. The parser is not a complete CDP/LLDP parser and can omit or misinterpret variants. Old graphs retain their old potentially collapsed links; correcting them requires explicitly reprocessing preserved reports/raw evidence, which this upgrade does not do or overwrite. Collector status categories are transport/collection outcomes, not proof a target is offline.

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

For an air-gapped Linux host, build on a compatible system, transfer the entire unpopulated onedir bundle and `.env.example` using approved removable media, verify the transfer per site policy, then set up `.env` in the executable directory. No Python or package installation is needed on the destination. Under the service account, supply the **same retained** `NETWORK_MAP_FERNET_KEY` from your approved secret manager to each enrollment and server process, then run interactively:

```sh
./network-map configure-credentials primary
./network-map configure-credentials secondary  # if needed
./network-map
```

Use the executable in the same deployment directory for enrollment and service; both resolve the same `.env` and data directory regardless of the current working directory. Usernames are echoed; passwords and enable secrets are prompted without echo and must not be passed as arguments. Enrollment requires a terminal and verifies existing profiles can be decrypted before overwriting one. Invalid or missing keys fail; do not generate a fresh key at each launch. Retain the original key securely and back it up separately from the database; losing it makes existing profiles unrecoverable. Keep keys and populated state off the transfer bundle. Environment variables can be exposed to privileged processes: use your site's service-manager/secret-manager protections. On Windows use `network-map.exe configure-credentials primary` (or `secondary`); Windows packaging and enrollment have not been tested here.

## Current initial scope

The collector is intentionally IOS/IOS-XE SSH only. It gathers focused read-only evidence: `show version`, CDP/LLDP neighbor detail, interface status, trunks, and MAC address table. `show tech-support` is optional and potentially slow and sensitive. It does not alter device configuration, CDP/LLDP, SNMP, or switchports. Start with an authorized `/32` pilot. See [focused collection limitations](FOCUSED-COLLECTION.md); native LLDP detail is retained as raw evidence but is not parsed into graph edges.

## GitHub Actions

The repository includes workflows for CodeQL scanning and Linux/Windows build and test jobs. GitHub must have Code Scanning enabled for CodeQL uploads; if using the included advanced CodeQL workflow, do not enable a conflicting default setup. Workflow results are available after the project is pushed to GitHub.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest -q
```

### Manual map annotations

Treat run directories, their ancestors, topology files and lock files as trusted local state. Do not modify, replace or delete a run or its topology while it is being viewed or edited. Overlay saves recheck the topology after acquiring the editor lock, but external writers do not acquire that lock: changes after the check can still race with a save. The lock and revision protect only cooperating overlay writers, not hostile local processes or filesystem manipulation. Overlay reads do not create lock files.

On Linux, open **Manual map edits** to rename a selected device, hide or restore an observed relationship, add or remove a manual relationship, and save dragged positions. These changes affect this run's display only; save explicitly. Use hide plus a manual link to express a correction. Manual labels are marked and manual links are dashed magenta. They are not evidence. Conflict analysis still uses the entire original topology, including hidden records. Reports and `topology.json` are never changed. Reset view clears saved positions in the pending edits; save to persist that reset.

The run-local `manual-map.json` is a bounded overlay, not a history or audit log. Clear edits and save to revert; there is no per-edit undo/history or user attribution. Concurrent saves use revisions: on conflict, reload to see the other session's edits (unsaved edits will be lost). Overlays are tied to the original graph content: if topology changes externally, the original graph remains viewable but the overlay is not applied or editable until an operator reviews it. Back up and remove the overlay to start afresh; do not treat it as observed data. The state directories must remain trusted and writable only by the operator. Editing is Linux-only; on other systems the original map remains viewable. No server bind or authentication settings are changed.

Security: the service has no built-in authentication and must remain loopback-only on a trusted workstation. Overlay writes require an exact loopback same-origin header, JSON and a custom header. The collection endpoint uses JSON and confirmation but lacks the overlay's explicit origin/host check or a CSRF token; this is not a general authentication or DNS-rebinding defense. Do not expose it to untrusted networks or untrusted local users. Reverse-proxy deployments need separately designed and tested authentication, TLS, host validation and CSRF controls; the overlay write's loopback-only origin check will not work through an arbitrary external origin.
