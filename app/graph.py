from __future__ import annotations

import json
import re
from pathlib import Path

_NEIGHBOR = re.compile(r"Device ID:\s*(?P<device>[^\r\n]+).*?Interface:\s*(?P<local>[^,\r\n]+),.*?Port ID.*?:\s*(?P<remote>[^\r\n]+)", re.IGNORECASE | re.DOTALL)


def build_graph(reports_dir: Path, topology_path: Path) -> dict:
    nodes, edges, seen_edges = [], [], set()
    reports = []
    by_name = {}
    for report in sorted(reports_dir.glob("*.md")):
        content = report.read_text(encoding="utf-8", errors="replace")
        node_id = report.stem
        name = content.splitlines()[0][2:] if content.startswith("# ") else node_id
        reports.append((node_id, content))
        by_name.setdefault(name, []).append(node_id)
        nodes.append({"id": node_id, "label": name, "kind": "switch", "report_id": node_id})
    for node_id, content in reports:
        for match in _NEIGHBOR.finditer(content):
            neighbor = match.group("device").strip()
            matches = by_name.get(neighbor, [])
            neighbor_id = matches[0] if len(matches) == 1 else f"neighbor-{neighbor.encode('utf-8').hex()}"
            key = tuple(sorted((node_id, neighbor_id)))
            if key in seen_edges:
                continue
            seen_edges.add(key)
            edges.append({"id": f"{key[0]}--{key[1]}", "source": node_id, "target": neighbor_id, "label": f"{match.group('local').strip()} ↔ {match.group('remote').strip()}", "confidence": "observed"})
            if not any(n["id"] == neighbor_id for n in nodes):
                nodes.append({"id": neighbor_id, "label": neighbor, "kind": "neighbor", "report_id": None})
    graph = {"nodes": nodes, "edges": edges}
    topology_path.parent.mkdir(parents=True, exist_ok=True)
    topology_path.write_text(json.dumps(graph, indent=2), encoding="utf-8")
    return graph


def load_graph(run_dir: Path) -> dict:
    topology = run_dir / "topology.json"
    if not topology.exists():
        return {"nodes": [], "edges": []}
    return json.loads(topology.read_text(encoding="utf-8"))
