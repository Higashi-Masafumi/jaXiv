"""Integration fixtures that run Alembic migrations against the local Supabase Postgres.

Each test gets a throwaway database on the local Supabase cluster (``supabase start``),
so the developer's own ``postgres`` database is never touched.
"""

import asyncio
import tomllib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2.extensions import connection as PgConnection
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from uuid6 import uuid7

from controller.chat import router as chat_router
from controller.blog import router as blog_router
from controller.pdf import router as pdf_router
from domain.entities import AuthUser
from domain.value_objects import GenerationKind, UserId, UserRole
from infrastructure.dependencies import (
	get_chat_thread_unit_of_work,
	get_enabled_generation_kinds,
	get_generation_job_unit_of_work,
	get_optional_user_id,
	get_required_auth_user,
	get_sse_blog_post_unit_of_work,
	get_required_user_id,
	get_uploaded_pdf_storage_repository,
	get_uploaded_pdf_unit_of_work,
)
from infrastructure.postgres import (
	PostgresChatThreadUnitOfWork,
	PostgresGenerationJobUnitOfWork,
	PostgresUploadedPdfUnitOfWork,
	get_async_session,
)
from infrastructure.postgres.unit_of_work.blog_post_unit_of_work import PostgresBlogPostUnitOfWork
from infrastructure.s3 import S3UploadedPdfStorageRepository
from infrastructure.s3.client import S3Client, create_s3_client
from infrastructure.s3.config import S3StorageConfig
from middlewares.exception_handler import ExceptionHandler

LOCAL_SUPABASE_HOST = '127.0.0.1:54322'
LOCAL_SUPABASE_ADMIN_URL = f'postgresql://postgres:postgres@{LOCAL_SUPABASE_HOST}/postgres'
ALEMBIC_INI_PATH = Path(__file__).resolve().parents[2] / 'alembic.ini'

# A fresh database lacks what Supabase sets up in its own `postgres` database:
# the `auth.uid()` helper used by existing RLS policies, the `extensions` schema and Vault,
# and the default grants that expose every new `public` object to the client roles.
# Reproducing the grants is what makes the "clients cannot access" assertions meaningful.
SUPABASE_BOOTSTRAP_SQL = """
CREATE SCHEMA extensions;
CREATE EXTENSION supabase_vault;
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


# region Uploaded PDF API

LOCAL_S3_CONFIG = S3StorageConfig(
	# Fixed keys of the local Supabase CLI (same values as docker-compose.yml).
	s3_endpoint_url='http://127.0.0.1:54321/storage/v1/s3',
	# Signed for another host than the backend uses, like docker-compose.yml does.
	s3_presign_endpoint_url='http://localhost:54321/storage/v1/s3',
	s3_access_key_id=SecretStr('625729a08b95bf1b7ff351a663f3a23c'),
	s3_secret_access_key=SecretStr(
		'850181e4652dd023b7a98c58ae0d2d34bd487ee0cc3254aed6eda37307425907'
	),
	s3_region='local',
	uploaded_pdfs_bucket_name=f'uploaded-pdfs-test-{uuid7().hex[:12]}',
)


async def _run_s3(action: Callable[[S3Client], Awaitable[object]]) -> None:
	async with create_s3_client(LOCAL_S3_CONFIG) as s3:
		await action(s3)


async def _empty_and_delete_bucket(s3: S3Client) -> None:
	bucket = LOCAL_S3_CONFIG.uploaded_pdfs_bucket_name
	listed = await s3.list_objects_v2(Bucket=bucket)
	for obj in listed.get('Contents', []):
		await s3.delete_object(Bucket=bucket, Key=obj['Key'])
	await s3.delete_bucket(Bucket=bucket)


@pytest.fixture(scope='session')
def private_bucket() -> Iterator[S3StorageConfig]:
	"""A private bucket on the local Supabase Storage, removed after the session."""
	asyncio.run(
		_run_s3(lambda s3: s3.create_bucket(Bucket=LOCAL_S3_CONFIG.uploaded_pdfs_bucket_name))
	)
	try:
		config_path = ALEMBIC_INI_PATH.parents[1] / 'supabase' / 'config.toml'
		with config_path.open('rb') as config_file:
			bucket_config = tomllib.load(config_file)['storage']['buckets']['uploaded-pdfs']
		with psycopg2.connect(LOCAL_SUPABASE_ADMIN_URL) as conn, conn.cursor() as cursor:
			cursor.execute(
				'UPDATE storage.buckets SET allowed_mime_types = %s WHERE id = %s',
				(bucket_config['allowed_mime_types'], LOCAL_S3_CONFIG.uploaded_pdfs_bucket_name),
			)
		conn.close()
		yield LOCAL_S3_CONFIG
	finally:
		asyncio.run(_run_s3(_empty_and_delete_bucket))


class CurrentUser:
	"""Who the test client is signed in as; ``None`` means no bearer token.

	Signed-in users are on the free plan, so the monthly generation limit applies.
	"""

	def __init__(self) -> None:
		self.user_id: uuid.UUID | None = uuid.uuid4()
		self.enabled_kinds: frozenset[GenerationKind] = frozenset(GenerationKind)


@pytest.fixture
def current_user() -> CurrentUser:
	return CurrentUser()


@pytest.fixture
def session_factory(
	database_url: str, upgrade: Callable[[str], None]
) -> async_sessionmaker[AsyncSession]:
	"""Async sessions on the test database migrated to head."""
	upgrade('head')
	return async_sessionmaker(
		create_async_engine(
			database_url.replace('postgresql://', 'postgresql+asyncpg://', 1), poolclass=NullPool
		),
		expire_on_commit=False,
	)


@pytest.fixture
def pdf_api(
	session_factory: async_sessionmaker[AsyncSession],
	private_bucket: S3StorageConfig,
	current_user: CurrentUser,
) -> Iterator[TestClient]:
	"""The uploaded-PDF API on a migrated throwaway DB and a private test bucket.

	Writes go through the unit of work, reads through the request-scoped session.
	"""

	async def request_session() -> AsyncIterator[AsyncSession]:
		async with session_factory() as session:
			yield session

	def signed_in_user() -> uuid.UUID:
		if current_user.user_id is None:
			raise HTTPException(status_code=401, detail='Authentication required.')
		return current_user.user_id

	def signed_in_auth_user() -> AuthUser:
		return AuthUser(user_id=UserId(signed_in_user()), role=UserRole.FREE)

	app = FastAPI()
	app.add_middleware(ExceptionHandler)
	app.include_router(pdf_router)
	app.include_router(blog_router)
	app.include_router(chat_router)
	app.dependency_overrides[get_uploaded_pdf_unit_of_work] = lambda: (
		PostgresUploadedPdfUnitOfWork(session_factory=session_factory)
	)
	app.dependency_overrides[get_async_session] = request_session
	app.dependency_overrides[get_uploaded_pdf_storage_repository] = lambda: (
		S3UploadedPdfStorageRepository(config=private_bucket)
	)
	app.dependency_overrides[get_chat_thread_unit_of_work] = lambda: (
		PostgresChatThreadUnitOfWork(session_factory=session_factory)
	)
	app.dependency_overrides[get_generation_job_unit_of_work] = lambda: (
		PostgresGenerationJobUnitOfWork(session_factory=session_factory)
	)
	app.dependency_overrides[get_enabled_generation_kinds] = lambda: current_user.enabled_kinds
	app.dependency_overrides[get_optional_user_id] = lambda: current_user.user_id
	app.dependency_overrides[get_sse_blog_post_unit_of_work] = lambda: (
		PostgresBlogPostUnitOfWork(session_factory=session_factory)
	)
	app.dependency_overrides[get_required_user_id] = signed_in_user
	app.dependency_overrides[get_required_auth_user] = signed_in_auth_user
	with TestClient(app) as client:
		yield client


# endregion
