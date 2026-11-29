import json
import os
import tempfile
import unittest
from unittest import mock

from cooptools.qualifiers import PatternMatchQualifier
from sqlalchemy import text

import coopstorage.storage.loc_load.channel_processors as cps
import coopstorage.storage.loc_load.dcs as dcs
from coopstorage.enums import StorageTopic
from coopstorage.storage.layout_manager import sqlite_layout_manager
from coopstorage.storage.loc_load.data.sqlite import db as sqlite_db
from coopstorage.storage.loc_load.location import Location
from coopstorage.storage.loc_load.qualifiers import ContainerQualifier, LocationQualifier
from coopstorage.storage.loc_load.transferRequest import TransferRequestCriteria


def _loc(loc_id: str) -> Location:
    return Location(
        id=loc_id,
        location_meta=dcs.LocationMeta(dims=(1000, 1000, 1000), channel_processor=cps.OMNIChannelProcessor(),
                                       capacity=1),
        coords=(0.0, 0.0, 0.0),
    )


def _at(loc_id: str) -> LocationQualifier:
    return LocationQualifier(id_pattern=PatternMatchQualifier(regex=f'^{loc_id}$'))


_MOVE_C1_TO_DST = TransferRequestCriteria(
    container_query_args=ContainerQualifier(pattern=PatternMatchQualifier(regex='^C1$')),
    source_loc_query_args=_at('SRC'),
    dest_loc_query_args=_at('DST'),
)


class _RecordingSink:
    """
    Records each event with the committed placement at the moment it was published. It reads on
    its own connection: get_session() would join an open transaction and see uncommitted writes.
    """

    def __init__(self):
        self.events = []

    def publish(self, topic, payload):
        with sqlite_db.get_engine().connect() as conn:
            rows = conn.execute(text(
                'SELECT l.id, c.slots FROM locations l JOIN channels c ON l.channel_id = c.id')).fetchall()
        placement = {loc_id: [cid for cid in json.loads(slots) if cid is not None] for loc_id, slots in rows}
        self.events.append((topic, payload, placement))


class TestAtomicTransfers(unittest.TestCase):

    def setUp(self):
        fd, self._db_path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        self.sink = _RecordingSink()
        self.manager = sqlite_layout_manager(url=f'sqlite:///{self._db_path}', event_sink=self.sink)
        self.layout_id = str(self.manager.create_layout('l1').id)
        self.storage = self.manager.get_storage(self.layout_id)
        self.storage.register_locs(locs=[_loc('SRC'), _loc('DST')])
        self.storage.handle_transfer_requests([
            TransferRequestCriteria(new_container=dcs.Container(id='C1'), dest_loc_query_args=_at('SRC')),
        ])
        self.sink.events.clear()

    def tearDown(self):
        sqlite_db.get_engine().dispose()
        os.unlink(self._db_path)

    def _placement(self, storage) -> dict:
        return {str(loc_id): [str(c) for c in loc.ContainerIds] for loc_id, loc in storage.get_locs().items()}

    def _reloaded(self):
        self.manager.evict(self.layout_id)
        return self.manager.get_storage(self.layout_id)

    def test_completed_move_is_committed(self):
        self.storage.handle_transfer_requests([_MOVE_C1_TO_DST])
        self.assertEqual(self._placement(self._reloaded()), {'SRC': [], 'DST': ['C1']})

    def test_failure_after_source_write_rolls_back_the_whole_move(self):
        loc_store = self.storage._data_store.LocationsData._data_store
        real_update = loc_store.update

        def crash_on_destination(items):
            items = list(items)
            if any(str(loc.Id) == 'DST' for loc in items):
                raise RuntimeError('simulated crash between the source and destination writes')
            return real_update(items)

        with mock.patch.object(loc_store, 'update', side_effect=crash_on_destination):
            with self.assertRaises(RuntimeError):
                self.storage.handle_transfer_requests([_MOVE_C1_TO_DST])

        expected = {'SRC': ['C1'], 'DST': []}
        self.assertEqual(self._placement(self.storage), expected, 'in-process view after rollback')
        self.assertEqual(self._placement(self._reloaded()), expected, 'database after rollback')
        self.assertEqual(self.sink.events, [], 'a rolled-back move publishes no events')

    def test_committed_move_publishes_its_events_after_the_commit(self):
        self.storage.handle_transfer_requests([_MOVE_C1_TO_DST])

        moved = [(payload, placement) for topic, payload, placement in self.sink.events
                 if topic == StorageTopic.CONTAINER_MOVED.value]
        self.assertEqual(len(moved), 1)
        payload, placement_when_published = moved[0]
        self.assertEqual(payload['layout_id'], self.layout_id)
        self.assertEqual(placement_when_published, {'SRC': [], 'DST': ['C1']},
                         'the move was already committed when its event went out')


if __name__ == '__main__':
    unittest.main()
