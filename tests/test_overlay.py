import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from app import main

pytestmark = pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux editing only')

@pytest.fixture
def fixture(tmp_path):
    runs = tmp_path / 'runs'
    run = runs / 'one'
    run.mkdir(parents=True)
    topology = {'schema_version': 2, 'nodes': [{'id': 'a', 'label': 'A'}, {'id': 'b', 'label': 'B'}], 'edges': [{'id': 'edge-0', 'source': 'a', 'target': 'b', 'observations': [{'report_id': 'a', 'local_port': 'Gi1'}]}]}
    (run / 'topology.json').write_text(json.dumps(topology))
    with patch.object(main, 'settings', replace(main.settings, runs_dir=runs)):
        with TestClient(main.app, base_url='http://127.0.0.1:8789') as client:
            yield client, run, topology

URL = '/api/runs/one/overlay'
HEADERS = {'origin': 'http://127.0.0.1:8789', 'x-map-edit': '1'}

def test_roundtrip_preserves_evidence_and_detects_stale(fixture):
    client, run, topology = fixture
    before = (run / 'topology.json').read_bytes()
    original = client.get(URL).json()
    edit = {**original, 'positions': {'a': {'x': 5, 'y': -9}}, 'labels': {'a': 'Corrected'}, 'hidden_edges': [0], 'manual_edges': [{'source': 'a', 'target': 'b', 'label': 'manual port'}]}
    response = client.put(URL, headers=HEADERS, json=edit)
    assert response.status_code == 200, response.text
    assert response.json()['revision'] == 1
    assert client.get(URL).json() == response.json()
    assert client.put(URL, headers=HEADERS, json=edit).status_code == 409
    assert (run / 'topology.json').read_bytes() == before
    assert client.get('/api/runs/one/graph').json() == topology
    updated = response.json()
    updated.update(positions={}, labels={}, hidden_edges=[], manual_edges=[])
    assert client.put(URL, headers=HEADERS, json=updated).status_code == 200

def test_reject_invalid_and_cross_origin(fixture):
    client, run, _ = fixture
    obj = client.get(URL).json()
    assert client.put(URL, json=obj).status_code == 403
    assert client.put(URL, headers={**HEADERS, 'origin': 'http://evil.example'}, json=obj).status_code == 403
    for key, bad in [('positions', {'a': {'x': float('inf'), 'y': 0}}), ('labels', {'unknown': 'x'}), ('hidden_edges', [5]), ('manual_edges', [{'source': 'a', 'target': 'a', 'label': ''}]), ('revision', True)]:
        value = {**obj, key: bad}
        response = client.put(URL, headers={**HEADERS, 'content-type': 'application/json'}, content=json.dumps(value))
        assert response.status_code == 400, (key, response.text)
    assert client.put(URL, headers={**HEADERS, 'content-type': 'application/json'}, content=' ' * (262144 + 1)).status_code == 413
    assert not (run / 'manual-map.json').exists()

def test_concurrent_writes_one_wins(fixture):
    client, run, _ = fixture
    obj = client.get(URL).json()
    def save(label):
        return client.put(URL, headers=HEADERS, json={**obj, 'labels': {'a': label}}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ['one', 'two'])) == [200, 409]

def test_symlinks_rejected(fixture, tmp_path):
    client, run, _ = fixture
    secret = tmp_path / 'secret'
    secret.write_text('SECRET')
    obj = client.get(URL).json()
    (run / 'manual-map.json').symlink_to(secret)
    assert client.get(URL).status_code == 500
    assert client.put(URL, headers=HEADERS, json=obj).status_code == 500
    assert secret.read_text() == 'SECRET'
    (run / 'manual-map.json').unlink()
    (run / '.manual-map.lock').unlink()
    (run / '.manual-map.lock').symlink_to(secret)
    assert client.get(URL).status_code == 200
    assert client.put(URL, headers=HEADERS, json=obj).status_code == 500

def test_changed_topology_refuses_old_overlay(fixture):
    client, run, topology = fixture
    edit = client.get(URL).json()
    assert client.put(URL, headers=HEADERS, json=edit).status_code == 200
    topology['edges'].reverse()
    topology['nodes'][0]['label'] = 'changed'
    (run / 'topology.json').write_text(json.dumps(topology))
    assert client.get(URL).status_code == 409
    assert client.put(URL, headers=HEADERS, json=edit).status_code == 409
