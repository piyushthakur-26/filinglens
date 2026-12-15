"""Alembic environment: runs raw-SQL migrations against DATABASE_URL (local, CI or Neon)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool

from backend.app.settings import get_settings


def _sqlalchemy_url(dsn: str) -> str:
    # psycopg 3 driver for SQLAlchemy
    for prefix in ("postgresql://", "postgres://"):
        if dsn.startswith(prefix):
            return "postgresql+psycopg://" + dsn[len(prefix) :]
    return dsn


def run_migrations_online() -> None:
    engine = create_engine(_sqlalchemy_url(get_settings().database_url), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
