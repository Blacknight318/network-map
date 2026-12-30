from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from collections import defaultdict
from pathlib import Path

_DEVICE = re.compile(r"^\s*Device ID:\s*(\S.*?)\s*$", re.I)
_PORTS = re.compile(r"^\s*Interface:\s*([^,\r\n]*),\s*Port ID(?:\s*\([^\r\n)]*\))?:\s*(.*?)\s*$", re.I)
_IP = re.compile(r"^\s*(?:IP(?:v4)? address|IP|IPv4):\s*(\S+)", re.I)
_LLDP_LOCAL = re.compile(r"^\s*Local (?:Intf|Interface):\s*(.*?)\s*$", re.I)
_LLDP_FIELD = re.compile(r"^\s*(System Name|Chassis id|Port id):\s*(.*?)\s*$", re.I)
_MANAGEMENT = re.compile(r"^- \*\*Management IP:\*\*\s*`([^`]+)`", re.M)
_BOUNDARY = re.compile(r"^\s*(?:-{4,}|#{1,2}\s|`{3}|[^\s#]+[#>]\s*(?:show\s|$))", re.I)


def records(content: str):
    record = None
    for line_no, line in enumerate(content.splitlines(), 1):
        local = _LLDP_LOCAL.match(line)
        if local:
            if record:
                yield record
            record = {'name': '', 'ips': [], 'local': local.group(1), 'remote': '', 'line': line_no, 'protocol': 'lldp'}
            continue
        match = _DEVICE.match(line)
        if match:
            if record:
                yield record
            record = {'name': match.group(1), 'ips': [], 'local': '', 'remote': '', 'line': line_no}
            continue
        if _BOUNDARY.match(line):
            if record:
                yield record
                record = None
            continue
        if record:
            field = _LLDP_FIELD.match(line) if record.get('protocol') == 'lldp' else None
            if field:
                key, value = field.group(1).lower(), field.group(2).strip()
                if key == 'system name' and value and value.lower() not in ('not advertised', 'not available'):
                    record['name'] = value
                elif key == 'chassis id':
                    record['chassis'] = value
                elif key == 'port id' and value.lower() not in ('not advertised', 'not available'):
                    record['remote'] = value
            match = _IP.match(line)
            if match:
                try:
                    ip = str(ipaddress.ip_address(match.group(1)))
                    if ip not in record['ips']:
                        record['ips'].append(ip)
                except ValueError:
                    pass
            match = _PORTS.match(line)
            if match:
                record['local'], record['remote'] = (v.strip() for v in match.groups())
    if record:
        yield record


def neighbors(content: str):
    # Legacy public helper returns only complete records.
    for r in records(content):
        if r['local'] and r['remote']:
            yield r['name'], r['local'], r['remote']


def _name(name):
    return name.strip().rstrip('.').casefold()


def _port(port):
    p = re.sub(r'\s+', '', port).casefold()
    for long, short in [('twentyfivegigabitethernet', 'twe'), ('twentyfivegige', 'twe'), ('tengigabitethernet', 'te'), ('fortygigabitethernet', 'fo'), ('hundredgigabitethernet', 'hu'), ('gigabitethernet', 'gi'), ('fastethernet', 'fa'), ('port-channel', 'po'), ('ethernet', 'eth')]:
        if p.startswith(long):
            return short + p[len(long):]
    return p


def build_graph(reports_dir: Path, topology_path: Path) -> dict:
    nodes, edges, reports = [], [], []
    exact, short, ips = defaultdict(set), defaultdict(set), defaultdict(set)
    node_ip = {}
    for report in sorted(reports_dir.glob('*.md')):
        content = report.read_text(encoding='utf-8', errors='replace')
        node_id = report.stem
        name = content.splitlines()[0][2:] if content.startswith('# ') else node_id
        match = _MANAGEMENT.search(content)
        try:
            ip = str(ipaddress.ip_address(match.group(1))) if match else None
        except ValueError:
            ip = None
        node_ip[node_id] = ip
        exact[_name(name)].add(node_id)
        short[_name(name).split('.')[0]].add(node_id)
        if ip:
            ips[ip].add(node_id)
        reports.append((node_id, content))
        nodes.append({'id': node_id, 'label': name, 'kind': 'switch', 'report_id': node_id})
    pending = []
    for source, content in reports:
        for r in records(content):
            if not r['name']:
                r['name'] = r.get('chassis') or '(unknown LLDP neighbor)'
            name = _name(r['name'])
            name_ip = None
            try:
                name_ip = str(ipaddress.ip_address(name))
                if name_ip not in r['ips']:
                    r['ips'].append(name_ip)
            except ValueError:
                pass
            name_matches = exact.get(name, set()) or (set() if name_ip else short.get(name.split('.')[0], set()))
            # Short/FQDN aliases only: never equate distinct FQDNs.
            if '.' in name and name not in exact:
                name_matches = {i for i in name_matches if any(_name(n['label']) == name.split('.')[0] for n in nodes if n['id'] == i)}
            ip_matches = set().union(*(ips.get(ip, set()) for ip in r['ips'])) if r['ips'] else set()
            ambiguous = len(name_matches) > 1 or len(ip_matches) > 1
            conflict = bool(name_matches and ip_matches and name_matches != ip_matches)
            if len(name_matches) == 1 and r['ips']:
                candidate = next(iter(name_matches))
                if node_ip[candidate] and node_ip[candidate] not in r['ips']:
                    conflict = True
            matches = ip_matches or name_matches
            resolution = 'unresolved' if ambiguous or conflict else ('collected' if len(matches) == 1 else 'neighbor-only')
            if resolution == 'collected':
                target = next(iter(matches))
            else:
                # Without a collected identity, each record remains distinct.
                identity = f"{source}:{r['line']}"
                target = 'neighbor-' + hashlib.sha256(identity.encode()).hexdigest()[:24]
                if not any(n['id'] == target for n in nodes):
                    nodes.append({'id': target, 'label': r['name'], 'kind': 'neighbor', 'resolution': resolution, 'report_id': None})
            obs = {'report_id': source, 'line': r['line'], 'neighbor': r['name'], 'management_ips': r['ips'], 'local_port': r['local'], 'remote_port': r['remote'], 'resolution': resolution, 'protocol': r.get('protocol', 'cdp')}
            pending.append({'source': source, 'target': target, 'local': r['local'], 'remote': r['remote'], 'observation': obs})
    # Pair only opposite complete observations with the same collected endpoints and ports.
    used = set()
    for i, item in enumerate(pending):
        if i in used:
            continue
        observations = [item['observation']]
        if item['observation']['resolution'] == 'collected' and item['source'] != item['target'] and item['local'] and item['remote']:
            for j in range(i + 1, len(pending)):
                other = pending[j]
                if j not in used and other['observation']['resolution'] == 'collected' and other['source'] == item['target'] and other['target'] == item['source'] and _port(other['local']) == _port(item['remote']) and _port(other['remote']) == _port(item['local']):
                    used.add(j)
                    observations.append(other['observation'])
                    break
        label = f"{item['local'] or '?'} ↔ {item['remote'] or '?'}"
        edges.append({'id': f'edge-{i}', 'source': item['source'], 'target': item['target'], 'label': label, 'confidence': 'observed', 'observations': observations})
    graph = {'schema_version': 2, 'nodes': nodes, 'edges': edges}
    topology_path.parent.mkdir(parents=True, exist_ok=True)
    topology_path.write_text(json.dumps(graph, indent=2), encoding='utf-8')
    return graph


def load_graph(run_dir: Path) -> dict:
    topology = run_dir / 'topology.json'
    if not topology.exists():
        return {'nodes': [], 'edges': []}
    return json.loads(topology.read_text(encoding='utf-8'))
