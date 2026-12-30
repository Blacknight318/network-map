import json
from contextlib import contextmanager
from unittest.mock import patch

from app import main
from tests.test_overlay import fixture, URL, HEADERS


def test_get_does_not_create_lock(fixture):
    client, run, _ = fixture
    assert client.get(URL).status_code == 200
    assert not (run / '.manual-map.lock').exists()


def test_topology_changed_while_waiting_for_lock(fixture):
    client, run, topology = fixture
    value = client.get(URL).json()
    original = main.overlay.locked_run
    @contextmanager
    def changed(*args):
        topology['nodes'][0]['label'] = 'changed while waiting'
        (run / 'topology.json').write_text(json.dumps(topology))
        with original(*args) as fd:
            yield fd
    with patch.object(main.overlay, 'locked_run', changed):
        response = client.put(URL, headers=HEADERS, json=value)
    assert response.status_code == 409
    assert not (run / 'manual-map.json').exists()


def test_legacy_graph_roundtrip(fixture):
    client, run, _ = fixture
    legacy = {'nodes': [{'id': 'a', 'label': 'A'}, {'id': 'b', 'label': 'B'}],
              'edges': [{'source': 'a', 'target': 'b', 'label': 'legacy'}]}
    path = run / 'topology.json'
    path.write_text(json.dumps(legacy))
    before = path.read_bytes()
    value = client.get(URL).json()
    value['positions'] = {'a': {'x': 100, 'y': 200}}
    value['hidden_edges'] = [0]
    assert client.put(URL, headers=HEADERS, json=value).status_code == 200
    assert client.get(URL).json()['positions'] == value['positions']
    assert path.read_bytes() == before
