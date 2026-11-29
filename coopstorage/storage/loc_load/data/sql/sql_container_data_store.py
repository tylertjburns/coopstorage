import logging
import uuid
from typing import Dict, Iterable, List

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

import coopstorage.storage.loc_load.dcs as dcs
from coopstorage.storage.loc_load.exceptions import DuplicateRecordException
from cooptools.protocols import UniqueIdentifier
from cooptools.qualifiers import PatternMatchQualifier

from .container_codec import container_to_row, row_to_container
from .tables import containers as ctr_table

logger = logging.getLogger(__name__)


class SqlContainerDataStore:
    """
    DataStoreProtocol implementation for Container objects backed by any SQL database.

    Scoped to one layout_id, with the same lazily-loaded in-process cache as
    SqlLocationDataStore. Lookups match on str(id), since location slots hold container
    ids as strings once saved. Results are keyed like InMemoryDataStore: get() by each
    container's own id, get(ids=...) by the ids the caller passed, so `get(ids=[cid])[cid]`
    works whether cid is a UUID or its string form.

    session_factory: a zero-argument callable that returns a context manager
    yielding a SQLAlchemy Session (same signature as get_session() in db modules).
    """

    def __init__(self, layout_id: str, session_factory):
        self._layout_id = uuid.UUID(str(layout_id))
        self._session_factory = session_factory
        self._cache: Dict[str, dcs.Container] = {}
        self._cache_valid = False

    def invalidate_cache(self):
        self._cache = {}
        self._cache_valid = False

    def _ensure_cache(self):
        if not self._cache_valid:
            with self._session_factory() as sess:
                rows = sess.execute(select(ctr_table).where(ctr_table.c.layout_id == self._layout_id)).fetchall()
            self._cache = {row.id: row_to_container(row) for row in rows}
            self._cache_valid = True

    def _where_ids(self, ids: List[str]):
        return and_(ctr_table.c.layout_id == self._layout_id, ctr_table.c.id.in_(ids))

    def _cache_put(self, items: List[dcs.Container]):
        if self._cache_valid:
            for c in items:
                self._cache[str(c.id)] = c

    # ── DataStoreProtocol ─────────────────────────────────────────────────────

    def add(self, items: Iterable[dcs.Container]) -> 'SqlContainerDataStore':
        items_list = list(items)
        if not items_list:
            return self
        try:
            with self._session_factory() as sess:
                sess.execute(insert(ctr_table), [container_to_row(c, self._layout_id) for c in items_list])
        except IntegrityError as exc:
            raise DuplicateRecordException(
                f"One or more containers already exist in layout {self._layout_id}"
            ) from exc
        self._cache_put(items_list)
        return self

    def update(self, items: Iterable[dcs.Container]) -> 'SqlContainerDataStore':
        items_list = list(items)
        with self._session_factory() as sess:
            for c in items_list:
                row = container_to_row(c, self._layout_id)
                result = sess.execute(update(ctr_table).where(self._where_ids([row['id']])).values(**row))
                if result.rowcount == 0:
                    logger.warning("update: container %s not found in layout %s — skipping", c.id, self._layout_id)
        self._cache_put(items_list)
        return self

    def add_or_update(self, items: Iterable[dcs.Container]) -> 'SqlContainerDataStore':
        items_list = list(items)
        if not items_list:
            return self
        with self._session_factory() as sess:
            existing = set(sess.execute(
                select(ctr_table.c.id).where(self._where_ids([str(c.id) for c in items_list]))
            ).scalars())
            for c in items_list:
                row = container_to_row(c, self._layout_id)
                if row['id'] in existing:
                    sess.execute(update(ctr_table).where(self._where_ids([row['id']])).values(**row))
                else:
                    sess.execute(insert(ctr_table).values(**row))
        self._cache_put(items_list)
        return self

    def remove(
        self,
        items: Iterable[dcs.Container] = None,
        cursor_range=None,
        ids: Iterable[UniqueIdentifier] = None,
    ) -> 'SqlContainerDataStore':
        target_ids = [str(c.id) for c in items or []] + [str(i) for i in ids or []]
        if not target_ids:
            return self
        with self._session_factory() as sess:
            sess.execute(delete(ctr_table).where(self._where_ids(target_ids)))
        for cid in target_ids:
            self._cache.pop(cid, None)
        return self

    def get(
        self,
        cursor_range=None,
        ids: Iterable[UniqueIdentifier] = None,
        limit: int = None,
        query: Dict = None,
        id_query: PatternMatchQualifier = None,
    ) -> Dict[UniqueIdentifier, dcs.Container]:
        self._ensure_cache()
        if ids is not None:
            result = {i: self._cache[str(i)] for i in ids if str(i) in self._cache}
        else:
            result = {c.id: c for c in self._cache.values()}

        if id_query is not None:
            qual = id_query.qualify([str(k) for k in result])
            result = {k: v for k, v in result.items() if qual[str(k)].result}

        if limit is not None:
            result = dict(list(result.items())[:limit])
        return result

    def iter_values(self) -> Iterable[dcs.Container]:
        self._ensure_cache()
        return list(self._cache.values())

    def count(self) -> int:
        self._ensure_cache()
        return len(self._cache)

    def clear(self) -> 'SqlContainerDataStore':
        with self._session_factory() as sess:
            sess.execute(delete(ctr_table).where(ctr_table.c.layout_id == self._layout_id))
        self._cache = {}
        self._cache_valid = True
        return self

    def __contains__(self, item) -> bool:
        self._ensure_cache()
        return str(item.id if hasattr(item, 'id') else item) in self._cache
