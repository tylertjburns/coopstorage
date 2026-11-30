import unittest
from unittest import mock

from cooptools.qualifiers import PatternMatchQualifier

import coopstorage.storage.loc_load.channel_processors as cps
import coopstorage.storage.loc_load.dcs as dcs
from coopstorage.enums import StorageTopic
from coopstorage.storage.api.routers.v1.heatmap_tracker import HeatmapTracker
from coopstorage.storage.loc_load.event_bus import StorageEvent, StorageEventBus
from coopstorage.storage.loc_load.location import Location
from coopstorage.storage.loc_load.qualifiers import ContainerQualifier, LocationQualifier
from coopstorage.storage.loc_load.storage import Storage
from coopstorage.storage.loc_load.transferRequest import TransferRequestCriteria


def _storage(storage_id: str, **kwargs) -> Storage:
    locs = [
        Location(id=loc_id,
                 location_meta=dcs.LocationMeta(dims=(1000, 1000, 1000), channel_processor=cps.OMNIChannelProcessor(),
                                                capacity=1),
                 coords=(0.0, 0.0, 0.0))
        for loc_id in ('SRC', 'DST')
    ]
    return Storage(id=storage_id, locs=locs, **kwargs)


def _at(loc_id: str) -> LocationQualifier:
    return LocationQualifier(id_pattern=PatternMatchQualifier(regex=f'^{loc_id}$'))


def _store_c1(storage: Storage):
    storage.handle_transfer_requests([
        TransferRequestCriteria(new_container=dcs.Container(id='C1'), dest_loc_query_args=_at('SRC')),
    ])


def _move_c1(storage: Storage):
    storage.handle_transfer_requests([
        TransferRequestCriteria(container_query_args=ContainerQualifier(pattern=PatternMatchQualifier(regex='^C1$')),
                                source_loc_query_args=_at('SRC'), dest_loc_query_args=_at('DST')),
    ])


class _ListSink:
    def __init__(self):
        self.events = []

    def publish(self, topic, payload):
        self.events.append((topic, payload))


class TestPerLayoutEvents(unittest.TestCase):

    def test_every_event_carries_the_storage_id_and_goes_to_its_sink(self):
        sink = _ListSink()
        storage = _storage('A', event_sink=sink)
        _store_c1(storage)
        _move_c1(storage)

        topics = {topic for topic, _ in sink.events}
        self.assertTrue({StorageTopic.LOCATION_REGISTERED.value, StorageTopic.CONTAINER_RESERVED.value,
                         StorageTopic.CONTAINER_MOVED.value} <= topics)
        self.assertEqual({payload['layout_id'] for _, payload in sink.events}, {'A'})

    def test_failed_transfer_publishes_none_of_its_events(self):
        sink = _ListSink()
        storage = _storage('A', event_sink=sink)
        _store_c1(storage)
        sink.events.clear()

        with mock.patch.object(storage, '_handle_transfer_request', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                _move_c1(storage)

        self.assertEqual(sink.events, [], 'reservation events from the failed transfer were dropped')

    def test_bus_subscriber_receives_only_its_layouts_events(self):
        bus = StorageEventBus()
        sub_a = bus.subscribe(layout_id='A')
        sub_all = bus.subscribe()

        _store_c1(_storage('A'))
        _store_c1(_storage('B'))
        bus._emit(StorageEvent('sim_status', {'running': False}))  # how simulate_router emits status

        def layouts(sub_id):
            return {e.payload.get('layout_id') for e in bus._subscribers[sub_id].buffer}

        self.assertEqual(layouts(sub_a), {'A', None}, 'layout A plus layout-less events only')
        self.assertTrue({'A', 'B', None} <= layouts(sub_all))

    def test_heatmap_records_the_reservation_at_the_source_and_ignores_other_layouts(self):
        storage_a, storage_b = _storage('A'), _storage('B')
        tracker = HeatmapTracker(storage_a)
        for s in (storage_a, storage_b):
            _store_c1(s)
            _move_c1(s)

        counts = tracker.get_counts()
        self.assertEqual(counts['load'], {'SRC': 1}, 'container reserved where it sat before the move')
        self.assertEqual(counts['location'], {'SRC': 1, 'DST': 1}, 'layout B not counted')


if __name__ == '__main__':
    unittest.main()
