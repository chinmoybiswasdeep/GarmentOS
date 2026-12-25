from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    """One transaction per request: commit on success, roll back on any exception."""
    with sessionmaker(get_engine(), expire_on_commit=False)() as session, session.begin():
        yield session
