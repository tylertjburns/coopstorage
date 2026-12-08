import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from coopstorage.storage.api.api_factory import storage_api_factory
from coopstorage.storage.layout_manager import sqlite_layout_manager
from coopstorage.storage.loc_load.data.sqlite import db as sqlite_db
from coopstorage.storage.loc_load.event_bus import StorageEventBus


def _loc(loc_id: str) -> dict:
    return {
        'id': loc_id,
        'coords': {'x': 0.0, 'y': 0.0, 'z': 0.0},
        'meta': {'dims': {'x': 1000.0, 'y': 1000.0, 'z': 1000.0},
                 'channel_processor_type': 'OMNIChannelProcessor', 'capacity': 1},
        'tree_labels': {'zone': 'Z1', 'aisle': 0, 'bay': 0, 'shelf': int(loc_id[-1])},
    }


_STORE_C1 = {'requests': [{'new_container': {'id': 'C1'}, 'dest_loc_query_args': {'at_least_capacity': 1}}]}


class TestV2LayoutScopedRoutes(unittest.TestCase):

    def setUp(self):
        fd, self._db_path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        self.manager = sqlite_layout_manager(url=f'sqlite:///{self._db_path}')
        self.bus = StorageEventBus()
        self.client = TestClient(storage_api_factory(layout_manager=self.manager, event_bus=self.bus),
                                 raise_server_exceptions=True)
        self.a = self._layout('a')
        self.b = self._layout('b')

    def tearDown(self):
        sqlite_db.get_engine().dispose()
        os.unlink(self._db_path)

    def _layout(self, name: str) -> str:
        layout_id = self.client.post('/v2/layouts', json={'name': name}).json()['id']
        self.client.put(f'/v2/layouts/{layout_id}/locations', json={'locations': [_loc('L1'), _loc('L2')]})
        return layout_id

    def _containers(self, layout_id: str) -> set:
        return set(self.client.get(f'/v2/layouts/{layout_id}/containers').json())

    def test_transfer_request_places_a_container_in_that_layout_only(self):
        resp = self.client.put(f'/v2/layouts/{self.a}/transferRequests', json=_STORE_C1)
        self.assertEqual(resp.status_code, 200, resp.text)

        self.assertEqual(self._containers(self.a), {'C1'})
        self.assertEqual(self._containers(self.b), set())
        self.assertEqual(self.client.get('/v1/containers').json(), {}, 'v1 global storage untouched')

        snapshot = self.client.get(f'/v2/layouts/{self.a}/snapshot').json()
        placed = [loc_id for loc_id, loc in snapshot['locations'].items() if 'C1' in loc['containers']]
        self.assertEqual(len(placed), 1)

    def test_containers_survive_a_restart(self):
        self.client.put(f'/v2/layouts/{self.a}/transferRequests', json=_STORE_C1)

        self.manager.evict(self.a)
        self.assertEqual(self._containers(self.a), {'C1'})

    def test_unknown_or_malformed_layout_is_404(self):
        for layout_id in ('00000000-0000-0000-0000-000000000000', 'not-a-uuid'):
            for path in ('containers', 'snapshot', 'tree/levels', 'heatmap'):
                resp = self.client.get(f'/v2/layouts/{layout_id}/{path}')
                self.assertEqual(resp.status_code, 404, f'{layout_id}/{path}')
            self.assertEqual(self.client.post(f'/v2/layouts/{layout_id}/subscribe').status_code, 404)

    def test_tree_reads_the_layouts_labels(self):
        self.assertEqual(self.client.get(f'/v2/layouts/{self.a}/tree/levels').json(),
                         ['zone', 'aisle', 'bay', 'shelf'])

    def test_subscriber_is_scoped_to_the_layout(self):
        sub_id = self.client.post(f'/v2/layouts/{self.a.upper()}/subscribe').json()['subscriber_id']
        self.assertEqual(self.bus._subscribers[sub_id].layout_id, self.a,
                         'the stored id, whatever case the URL used')

    def test_heatmap_counts_only_its_layout(self):
        # Trackers start counting when first requested.
        self.client.get(f'/v2/layouts/{self.a}/heatmap')
        self.client.get(f'/v2/layouts/{self.b}/heatmap')
        self.client.put(f'/v2/layouts/{self.a}/transferRequests', json=_STORE_C1)

        self.assertEqual(sum(self.client.get(f'/v2/layouts/{self.a}/heatmap').json()['location'].values()), 1)
        self.assertEqual(self.client.get(f'/v2/layouts/{self.b}/heatmap').json()['location'], {})


if __name__ == '__main__':
    unittest.main()
