"""One connection pool per database URL. Blocking, like the bucket client:
callers on the event loop go through `asyncio.to_thread`."""

from functools import lru_cache

from sqlalchemy import Engine, create_engine

from shared.config import get_setting


@lru_cache(maxsize=4)
def _engine(url: str) -> Engine:
    # pre_ping: a database restarted under a long-running worker costs one
    # quiet reconnect instead of one failed review. The short connect timeout
    # is what lets chat fall back quickly when there is no database at all.
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 3})


def get_engine() -> Engine:
    return _engine(get_setting().database_url)
