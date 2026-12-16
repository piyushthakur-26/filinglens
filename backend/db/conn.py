"""Postgres connections (psycopg 3). One pool per DSN; pgvector types registered on every connection."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pools: dict[str, ConnectionPool[psycopg.Connection[dict[str, Any]]]] = {}
_lock = threading.Lock()


def _configure(conn: psycopg.Connection[dict[str, Any]]) -> None:
    register_vector(conn)


def get_pool(dsn: str, *, max_size: int = 10) -> ConnectionPool[psycopg.Connection[dict[str, Any]]]:
    with _lock:
        pool = _pools.get(dsn)
        if pool is None:
            pool = ConnectionPool(
                dsn,
                min_size=1,
                max_size=max_size,
                kwargs={"row_factory": dict_row, "autocommit": False},
                configure=_configure,
                # Neon suspends idle compute and kills its connections; test each one on checkout so a
                # long PDF parse (or a quiet API) never gets handed a dead connection.
                check=ConnectionPool.check_connection,
                open=True,
                name="filinglens",
            )
            _pools[dsn] = pool
        return pool


@contextmanager
def connection(dsn: str) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Borrow a pooled connection; commits on success, rolls back on error."""
    with get_pool(dsn).connection() as conn:
        yield conn


def close_pools() -> None:
    with _lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()
