import os
import tempfile
import unittest
from unittest import mock

from cooptools.qualifiers import PatternMatchQualifier

import coopstorage.storage.loc_load.channel_processors as cps
import coopstorage.storage.loc_load.dcs as dcs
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


class TestAtomicTransfers(unittest.TestCase):

    def setUp(self):
        fd, self._db_path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        self.manager = sqlite_layout_manager(url=f'sqlite:///{self._db_path}')
        self.layout_id = str(self.manager.create_layout('l1').id)
        self.storage = self.manager.get_storage(self.layout_id)
        self.storage.register_locs(locs=[_loc('SRC'), _loc('DST')])
        self.storage.handle_transfer_requests([
            TransferRequestCriteria(new_container=dcs.Container(id='C1'), dest_loc_query_args=_at('SRC')),
        ])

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


if __name__ == '__main__':
    unittest.main()
