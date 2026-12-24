"""Versions of the administrative schema, independent from tenant migrations v3-v22.

Nothing runs at startup. The API migrates its own store with the first question about a person
of KronIAM. For the private process the operator migrates, and it refuses any other version.
"""

import os
import time

from sqlalchemy import Column, Float, Integer, Table, create_engine, inspect, select, text
from sqlalchemy.engine import make_url

from app.services import admin_snapshot as s
from app.services import admin_writer, company_store, identity_authority  # noqa: F401  (registers their tables)

schema_version = Table(
    "schema_version",
    s.metadata,
    Column("version", Integer, primary_key=True, autoincrement=False),
    Column("applied_at", Float, nullable=False),
)


def create_store(conn):
    s.metadata.create_all(conn)
    conn.execute(s.writer.insert().values(id=1, mode="auth", revision=0))


def create_companies(conn):
    """People, invitations and the administrator of the installation. A new store already has them."""
    s.metadata.create_all(conn)


# Append only: a released step is never edited.
MIGRATIONS = {1: create_store, 2: create_companies}
VERSION = max(MIGRATIONS)


def current_version(conn):
    schema = s.SCHEMA if conn.dialect.name == "postgresql" else None
    if not inspect(conn).has_table(schema_version.name, schema=schema):
        return 0
    return max(conn.scalars(select(schema_version.c.version)), default=0)


def migrate(engine):
    """Repeatable and safe to run twice at once. Returns the resulting version."""
    with s.bind(engine).begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(127001, 44)"))
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{s.SCHEMA}"'))
        version = current_version(conn)
        if version > VERSION:
            raise s.SnapshotError("the store belongs to a newer release")
        for step in range(version + 1, VERSION + 1):
            MIGRATIONS[step](conn)
            conn.execute(schema_version.insert().values(version=step, applied_at=time.time()))
        return VERSION


def product_engine():
    """Never falls back to DATABASE_URL, so nothing enables the store by accident."""
    url = make_url(os.environ["PRODUCT_ADMIN_DATABASE_URL"])
    if url.drivername != "postgresql+psycopg" or not url.database:
        raise ValueError("PostgreSQL required")
    return create_engine(url, hide_parameters=True, pool_pre_ping=True)


def require_current(engine):
    with s.bind(engine).connect() as conn:
        if current_version(conn) != VERSION:
            raise s.SnapshotError("run scripts.migrate_product_admin first")
