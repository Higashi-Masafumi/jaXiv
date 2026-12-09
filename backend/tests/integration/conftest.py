"""Integration fixtures that run Alembic migrations against the local Supabase Postgres.

Each test gets a throwaway database on the local Supabase cluster (``supabase start``),
so the developer's own ``postgres`` database is never touched.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2.extensions import connection as PgConnection
from uuid6 import uuid7

LOCAL_SUPABASE_HOST = '127.0.0.1:54322'
LOCAL_SUPABASE_ADMIN_URL = f'postgresql://postgres:postgres@{LOCAL_SUPABASE_HOST}/postgres'
ALEMBIC_INI_PATH = Path(__file__).resolve().parents[2] / 'alembic.ini'

# A fresh database lacks what Supabase sets up in its own `postgres` database:
# the `auth.uid()` helper used by existing RLS policies, and the default grants that
# expose every new `public` object to the client roles. Reproducing the grants is what
# makes the "clients cannot access" assertions meaningful.
SUPABASE_BOOTSTRAP_SQL = """
CREATE SCHEMA auth;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS
	$$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon, authenticated, service_role;
"""


def _run_admin(sql: str) -> None:
	conn = psycopg2.connect(LOCAL_SUPABASE_ADMIN_URL)
	conn.autocommit = True
	with conn.cursor() as cur:
		cur.execute(sql)
	conn.close()


@pytest.fixture
def database_url() -> Iterator[str]:
	"""URL of an empty, Supabase-like database dropped after the test."""
	name = f'jaxiv_test_{uuid7().hex}'
	_run_admin(f'CREATE DATABASE {name}')
	url = f'postgresql://postgres:postgres@{LOCAL_SUPABASE_HOST}/{name}'
	conn = psycopg2.connect(url)
	conn.autocommit = True
	with conn.cursor() as cur:
		cur.execute(SUPABASE_BOOTSTRAP_SQL)
	conn.close()
	yield url
	_run_admin(f'DROP DATABASE {name} WITH (FORCE)')


@pytest.fixture
def upgrade(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
	"""Apply Alembic migrations up to the given revision on the test database."""
	# alembic/env.py reads POSTGRES_URL; setting it here also wins over backend/.env.
	monkeypatch.setenv('POSTGRES_URL', database_url)

	def _upgrade(revision: str) -> None:
		command.upgrade(Config(str(ALEMBIC_INI_PATH)), revision)

	return _upgrade


@pytest.fixture
def head_db(database_url: str, upgrade: Callable[[str], None]) -> Iterator[PgConnection]:
	"""Connection (as the backend/worker `postgres` role) to a database migrated to head."""
	upgrade('head')
	conn = psycopg2.connect(database_url)
	yield conn
	conn.close()
