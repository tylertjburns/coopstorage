"""
Session handling shared by the SQLite and Postgres db modules.

get_session() opens a session and commits when its block ends, unless a transaction()
is already open in the current context. It then joins that session, and the outermost
transaction() commits once at the end, or rolls back every write made inside it.
"""
import contextvars
from contextlib import contextmanager
from typing import Callable

from sqlalchemy.orm import Session, sessionmaker


class SessionScope:
    def __init__(self, session_maker_provider: Callable[[], sessionmaker]):
        """session_maker_provider is called per transaction, so a db module can swap engines (e.g. set_url)."""
        self._session_maker_provider = session_maker_provider
        self._active: contextvars.ContextVar = contextvars.ContextVar(f'active_session_{id(self)}', default=None)

    @contextmanager
    def transaction(self):
        active = self._active.get()
        if active is not None:
            yield active
            return
        session: Session = self._session_maker_provider()()
        token = self._active.set(session)
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            self._active.reset(token)
            session.close()

    @contextmanager
    def get_session(self):
        with self.transaction() as session:
            yield session
