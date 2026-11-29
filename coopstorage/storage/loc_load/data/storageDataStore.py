from cooptools.dataStore.inMemoryDataStore import InMemoryDataStore
from cooptools.dataStore.dataStoreProtocol import DataStoreProtocol
import coopstorage.storage.loc_load.qualifiers as qs
from contextlib import contextmanager
from typing import Self, List, Iterable, Dict, Optional, Callable, ContextManager
from coopstorage.storage.loc_load import dcs
from coopstorage.storage.loc_load.location import Location
from coopstorage.storage.loc_load.transferRequest import TransferRequest
from cooptools.protocols import UniqueIdentifier

class ContainerDataStore:
    def __init__(self,
                 data_store: DataStoreProtocol):
        self._data_store = data_store

    def get(self,
            ids: Iterable[UniqueIdentifier]=None,
            qualifier: qs.ContainerQualifier=None,
            is_reserved: Optional[qs.ReservedProvider]=None) -> Dict[UniqueIdentifier, dcs.Container]:
        ret = self._data_store.get(ids=ids, id_query=qualifier.pattern if qualifier is not None else None)
        if qualifier is not None:
            ret = {k: v for k, v in ret.items() if qualifier.check_if_qualifies(v, is_reserved=is_reserved)}
        return ret

    def clear(self) -> Self:
        self._data_store.clear()
        return self

    def add(self, containers: Iterable[dcs.Container]):
        self._data_store.add(containers)
        return self

    def add_or_update(self, containers: Iterable[dcs.Container]):
        self._data_store.add_or_update(containers)
        return self

    def remove(self, containers: Iterable[dcs.Container]):
        self._data_store.remove(containers)
        return self

class LocationDataStore:
    def __init__(self,
                 data_store: DataStoreProtocol):
        self._data_store = data_store

    def get(self,
            qualifier: qs.LocationQualifier = None,
            ids: Iterable[UniqueIdentifier] = None,
            container_provider: qs.ContainerByIdProvider = None,
            is_reserved: Optional[qs.ReservedProvider] = None,
            is_container_reserved: Optional[qs.ReservedProvider] = None) -> Dict[UniqueIdentifier, Location]:
        if ids is not None:
            return self._data_store.get(ids=ids)

        ret = self._data_store.get(id_query=qualifier.id_pattern if qualifier is not None else None)
        if qualifier is not None:
            ret = {k: v for k, v in ret.items() if qualifier.check_if_qualifies(
                v, container_provider=container_provider,
                is_reserved=is_reserved, is_container_reserved=is_container_reserved)}
        return ret

    def clear(self) -> Self:
        self._data_store.clear()
        return self

    def iter_values(self) -> Iterable[Location]:
        return self._data_store.iter_values()

    def add(self, locs: Iterable[Location]):
        self._data_store.add(locs)
        return self

    def update(self, locs: Iterable[Location]):
        self._data_store.update(locs)
        return self

    def remove(self, locs: Iterable[Location] = None, ids: Iterable[UniqueIdentifier] = None):
        self._data_store.remove(locs, ids=ids)
        return self

    @property
    def supports_tree_labels(self) -> bool:
        return hasattr(self._data_store, 'get_tree_labels')

    def get_tree_labels(self, loc_id: UniqueIdentifier) -> Dict:
        if not self.supports_tree_labels:
            return {}
        return self._data_store.get_tree_labels(loc_id)

    def upsert_tree_labels(self, loc_id: UniqueIdentifier, tree_labels: Dict) -> None:
        if self.supports_tree_labels:
            self._data_store.upsert_tree_labels(loc_id, tree_labels)

class TransferRequestDataStore:
    def __init__(self,
                 data_store: DataStoreProtocol):
        self._data_store = data_store

    def get(self) -> Dict[UniqueIdentifier, TransferRequest]:
        ret = self._data_store.get()
        return ret

    def clear(self) -> Self:
        self._data_store.clear()
        return self

    def add(self, requests: Iterable[TransferRequest]) -> Self:
        self._data_store.add(requests)
        return self

    def remove(self, requests: Iterable[TransferRequest]):
        self._data_store.remove(requests)
        return self


class StorageDataStore:
    def __init__(self,
                 containers_data_store: DataStoreProtocol = None,
                 location_data_store: DataStoreProtocol = None,
                 transfer_request_data_store: DataStoreProtocol = None,
                 transaction_factory: Optional[Callable[[], ContextManager]] = None,
                 ):
        """
        transaction_factory: opens a transaction that the given stores join (e.g. a SQL db
        module's `transaction`). Without one, transaction() is a no-op, as for in-memory stores.
        """
        self._raw_stores = [s for s in (containers_data_store, location_data_store, transfer_request_data_store)
                            if s is not None]
        self._transaction_factory = transaction_factory
        self._containers_data_store: ContainerDataStore = ContainerDataStore(data_store=containers_data_store or InMemoryDataStore())
        self._locs_data_store: LocationDataStore = LocationDataStore(
            data_store=location_data_store or InMemoryDataStore())
        self._transfer_requests_data_store: TransferRequestDataStore = TransferRequestDataStore(
            data_store=transfer_request_data_store or InMemoryDataStore())

    @contextmanager
    def transaction(self):
        """
        Every store write inside the block commits together or not at all. On rollback the
        stores' caches are dropped, so the next read reloads what the database holds.
        """
        if self._transaction_factory is None:
            yield
            return
        try:
            with self._transaction_factory():
                yield
        except BaseException:
            for store in self._raw_stores:
                if hasattr(store, 'invalidate_cache'):
                    store.invalidate_cache()
            raise

    @property
    def ContainersData(self) -> ContainerDataStore:
        return self._containers_data_store

    @property
    def LocationsData(self):
        return self._locs_data_store

    @property
    def TransferRequestsData(self):
        return self._transfer_requests_data_store

    def clear(self):
        self._locs_data_store.clear()
        self._containers_data_store.clear()
        self._transfer_requests_data_store.clear()
