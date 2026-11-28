import os
import tempfile
import unittest
import uuid

from cooptools.qualifiers import WhiteBlackListQualifier

import coopstorage.storage.loc_load.channel_processors as cps
import coopstorage.storage.loc_load.dcs as dcs
from coopstorage.storage.layout_manager import sqlite_layout_manager
from coopstorage.storage.loc_load.data.sql.sql_container_data_store import SqlContainerDataStore
from coopstorage.storage.loc_load.data.sqlite import db as sqlite_db
from coopstorage.storage.loc_load.exceptions import DuplicateRecordException
from coopstorage.storage.loc_load.location import Location
from coopstorage.storage.loc_load.qualifiers import LocationQualifier
from coopstorage.storage.loc_load.transferRequest import TransferRequestCriteria

SKU_A = dcs.Resource(name='SKU_A', description='widget')
EACH = dcs.UnitOfMeasure(name='EA', dimensions=(1.0, 2.0, 3.0))
BOX = dcs.UnitOfMeasure(name='BOX')


def _full_container(cid='C1') -> dcs.Container:
    return dcs.Container(
        id=cid,
        uom=BOX,
        weight=12.5,
        contents=frozenset({dcs.ContainerContent(resource=SKU_A, uom=EACH, qty=3.0)}),
        uom_capacities=frozenset({dcs.UoMCapacity(uom=EACH, capacity=10.0)}),
        resource_qualifier=WhiteBlackListQualifier(white_list=[SKU_A], black_list=['legacy-name']),
        uom_qualifier=WhiteBlackListQualifier(black_list=[BOX]),
        details={'note': 'fragile'},
    )


class TestSqlContainerDataStore(unittest.TestCase):

    def setUp(self):
        fd, self._db_path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        self.manager = sqlite_layout_manager(url=f'sqlite:///{self._db_path}')
        self.layout_id = self.manager.create_layout('l1').id
        self.store = self._fresh()

    def tearDown(self):
        sqlite_db.get_engine().dispose()
        os.unlink(self._db_path)

    def _fresh(self, layout_id=None) -> SqlContainerDataStore:
        """A new store instance, so reads come from the database rather than the cache."""
        return SqlContainerDataStore(layout_id or self.layout_id, sqlite_db.get_session)

    def test_full_container_round_trips(self):
        self.store.add([_full_container()])
        c = self._fresh().get(ids=['C1'])['C1']

        self.assertEqual(c.uom.id, BOX.id)
        self.assertIsInstance(c.uom.id, uuid.UUID)
        self.assertEqual(c.weight, 12.5)
        (content,) = c.contents
        self.assertEqual((content.resource, content.resource.description, content.uom, content.qty),
                         (SKU_A, 'widget', EACH, 3.0))
        self.assertEqual(tuple(content.uom.dimensions), (1.0, 2.0, 3.0))
        (cap,) = c.uom_capacities
        self.assertEqual((cap.uom, cap.capacity), (EACH, 10.0))
        self.assertEqual(c.details, {'note': 'fragile'})
        self.assertEqual(c.resource_qualifier.black_list, ['legacy-name'])
        self.assertTrue(c.resource_qualifier.qualify([SKU_A])[SKU_A].result)
        self.assertFalse(c.uom_qualifier.qualify([BOX])[BOX].result)

    def test_uuid_id_lookup_is_keyed_by_the_callers_id(self):
        c = dcs.Container()
        self.store.add([c])
        fresh = self._fresh()
        self.assertEqual(fresh.get(ids=[c.id])[c.id].id, str(c.id))
        self.assertIn(c.id, fresh)

    def test_duplicate_add_raises(self):
        self.store.add([_full_container()])
        with self.assertRaises(DuplicateRecordException):
            self.store.add([_full_container()])

    def test_add_or_update_then_remove(self):
        self.store.add_or_update([dcs.Container(id='C1', weight=1.0)])
        self.store.add_or_update([dcs.Container(id='C1', weight=2.0), dcs.Container(id='C2')])
        fresh = self._fresh()
        self.assertEqual(fresh.get(ids=['C1'])['C1'].weight, 2.0)
        self.assertEqual(fresh.count(), 2)

        fresh.remove(ids=['C1'])
        self.assertEqual(set(self._fresh().get()), {'C2'})

    def test_containers_are_scoped_to_their_layout(self):
        other_id = self.manager.create_layout('l2').id
        self.store.add([dcs.Container(id='C1')])
        self._fresh(other_id).add([dcs.Container(id='C1')])

        self._fresh(other_id).clear()

        self.assertEqual(self._fresh(other_id).count(), 0)
        self.assertEqual(set(self._fresh().get()), {'C1'})

    def test_layout_containers_survive_storage_reload(self):
        storage = self.manager.get_storage(str(self.layout_id))
        storage.register_locs(locs=[Location(
            id='A',
            location_meta=dcs.LocationMeta(dims=(1000, 1000, 1000), channel_processor=cps.OMNIChannelProcessor(),
                                           capacity=1),
            coords=(0.0, 0.0, 0.0),
        )])
        storage.handle_transfer_requests([
            TransferRequestCriteria(new_container=_full_container(),
                                    dest_loc_query_args=LocationQualifier(at_least_capacity=1)),
        ])

        self.manager.evict(str(self.layout_id))
        reloaded = self.manager.get_storage(str(self.layout_id))

        self.assertIn('C1', reloaded.get_containers())
        (loc, containers), = reloaded.LocContainers.items()
        self.assertEqual([c.id for c in containers], ['C1'])


if __name__ == '__main__':
    unittest.main()
