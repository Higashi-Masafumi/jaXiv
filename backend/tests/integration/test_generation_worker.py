"""Generation worker: redelivery, retries and committing results exactly once (#116),
run as an HTTP service that drains the queue (#135), woken up by Supabase pg_cron (#136)."""

import asyncio
import json
import os
import re
import signal
import socket
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pymupdf
import psycopg2
import pytest
import uvicorn
import yaml
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg2 import errors
from psycopg2.extensions import connection as PgConnection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from application.services import RunningGenerationAttemptService
from application.usecase import DrainGenerationQueueUseCase, ProcessGenerationMessageUseCase
from domain.errors import (
	GenerationAttemptSupersededError,
	PermanentGenerationError,
	RetryableGenerationError,
)
from domain.gateways import (
	BlogOutput,
	GenerationOutput,
	GenerationRequest,
	IGenerationHandler,
	ProgressReporter,
	TranslationOutput,
)
from domain.value_objects import GenerationKind
from infrastructure.auth.config import AuthConfig, get_auth_config
from infrastructure.dependencies import get_drain_generation_queue_use_case
from infrastructure.generation.layout_translation import LayoutTranslationHandler
from infrastructure.postgres import PostgresGenerationJobUnitOfWork
from infrastructure.postgres.repositories import PostgresGenerationJobRepository
from infrastructure.s3 import S3UploadedPdfStorageRepository
from infrastructure.s3.config import S3StorageConfig
from tests import pdf_samples
from tests.integration.conftest import ALEMBIC_INI_PATH, CurrentUser
from worker import app as worker_app

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKER_TOKEN = 'test-generation-worker-token'
RUN_PATH = '/api/v1/internal/generation-worker/runs'
AUTHORIZED = {'Authorization': f'Bearer {WORKER_TOKEN}'}
WORKER_BASE_URL = 'http://generation-worker.test'
WAKEUP = 'generation_worker.request_run_if_messages_ready()'
REVISION_BEFORE_WAKEUP = 'd1de354bc9e5'


class FakeHandler(IGenerationHandler):
	"""Plays back one outcome per attempt: an exception to raise, or ``None`` to succeed."""

	def __init__(
		self,
		kind: GenerationKind,
		outcomes: list[Exception | None] | None = None,
		duration: timedelta = timedelta(0),
		progress: int = 50,
	) -> None:
		self._kind = kind
		self._progress = progress
		self._outcomes = outcomes or []
		self._duration = duration
		self.attempts: list[int] = []
		self.started = asyncio.Event()
		self.release = asyncio.Event()
		self.block = False

	@property
	def kind(self) -> GenerationKind:
		return self._kind

	async def generate(
		self, request: GenerationRequest, report_progress: ProgressReporter
	) -> GenerationOutput:
		self.attempts.append(request.attempt)
		self.started.set()
		await report_progress(self._progress)
		if self.block:
			await self.release.wait()
		await asyncio.sleep(self._duration.total_seconds())
		outcome = self._outcomes.pop(0) if self._outcomes else None
		if outcome is not None:
			raise outcome
		if self._kind == GenerationKind.BLOG:
			return BlogOutput(content=f'# blog from attempt {request.attempt}')
		return TranslationOutput(
			object_key=f'translations/{request.job.id}/attempt-{request.attempt}.pdf',
		)


@pytest.fixture
def db(database_url: str, pdf_api: TestClient) -> Iterator[PgConnection]:
	conn = psycopg2.connect(database_url)
	conn.autocommit = True
	yield conn
	conn.close()


def _accept(pdf_api: TestClient, kind: str = 'blog') -> tuple[str, str]:
	"""Register a PDF and request a generation; returns (pdf_id, generation_id)."""
	pdf_id = pdf_api.post(
		'/api/v1/pdfs', files={'file': ('paper.pdf', pdf_samples.text_pdf(), 'application/pdf')}
	).json()['pdf_id']
	generation_id = pdf_api.post(f'/api/v1/pdfs/{pdf_id}/jobs', json={'kind': kind}).json()[
		'generation_id'
	]
	return pdf_id, generation_id


def _worker(
	session_factory: async_sessionmaker[AsyncSession],
	handlers: list[IGenerationHandler],
	visibility_timeout: timedelta = timedelta(seconds=30),
	visibility_extension_interval: timedelta = timedelta(seconds=10),
	time_budget: timedelta = timedelta(minutes=5),
) -> DrainGenerationQueueUseCase:
	def unit_of_work() -> PostgresGenerationJobUnitOfWork:
		return PostgresGenerationJobUnitOfWork(session_factory=session_factory)

	return DrainGenerationQueueUseCase(
		generation_job_unit_of_work=unit_of_work,
		process_message=ProcessGenerationMessageUseCase(
			generation_job_unit_of_work=unit_of_work,
			handlers=handlers,
			running_attempt_service=RunningGenerationAttemptService(
				generation_job_unit_of_work=unit_of_work,
				visibility_timeout=visibility_timeout,
				visibility_extension_interval=visibility_extension_interval,
			),
			retry_delay=timedelta(0),
		),
		visibility_timeout=visibility_timeout,
		time_budget=time_budget,
	)


def _job(db: PgConnection, generation_id: str) -> tuple:
	with db.cursor() as cur:
		cur.execute(
			'SELECT status, attempt, progress, error_code, error_message FROM generation_jobs'
			' WHERE id = %s',
			(generation_id,),
		)
		row = cur.fetchone()
	assert row is not None
	return row


def _count(db: PgConnection, sql: str) -> int:
	with db.cursor() as cur:
		cur.execute(sql)
		row = cur.fetchone()
	return row[0] if row is not None else 0


def _queue_length(db: PgConnection) -> int:
	return _count(db, 'SELECT count(*) FROM pgmq.q_generation')


# region S1: visibility timeout, stopping and stale attempts


def test_long_job_keeps_its_message_hidden(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api)
	handler = FakeHandler(GenerationKind.BLOG, duration=timedelta(seconds=3))
	worker = _worker(
		session_factory,
		[handler],
		visibility_timeout=timedelta(seconds=1),
		visibility_extension_interval=timedelta(milliseconds=200),
	)
	other_worker = _worker(session_factory, [FakeHandler(GenerationKind.BLOG)])

	async def scenario() -> bool:
		processing = asyncio.create_task(worker.process_next_message())
		await handler.started.wait()
		# Well past the original 1 s visibility timeout, but the running attempt extended it.
		await asyncio.sleep(2)
		taken_by_other = await other_worker.process_next_message()
		await processing
		return taken_by_other

	assert asyncio.run(scenario()) is False
	assert handler.attempts == [1]
	assert _job(db, generation_id)[:3] == ('succeeded', 1, 100)
	assert _count(db, 'SELECT count(*) FROM blog_posts') == 1
	assert _queue_length(db) == 0


def test_stopped_worker_is_recovered_and_its_attempt_goes_stale(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api)
	stopped_handler = FakeHandler(GenerationKind.BLOG)
	stopped_handler.block = True
	stopped = _worker(
		session_factory,
		[stopped_handler],
		visibility_timeout=timedelta(seconds=1),
		visibility_extension_interval=timedelta(milliseconds=200),
	)
	recovering = _worker(session_factory, [FakeHandler(GenerationKind.BLOG)])

	async def scenario() -> None:
		processing = asyncio.create_task(stopped.process_next_message())
		await stopped_handler.started.wait()
		# The process dies: no more visibility extensions, no result.
		processing.cancel()
		await asyncio.gather(processing, return_exceptions=True)
		await asyncio.sleep(1.5)
		assert await recovering.process_next_message() is True

	asyncio.run(scenario())

	assert _job(db, generation_id)[:2] == ('succeeded', 2)

	async def stale_attempt() -> list[str]:
		rejected: list[str] = []
		async with session_factory() as session:
			job = await PostgresGenerationJobRepository(session).lock(uuid.UUID(generation_id))
			assert job is not None
			for name, change in (
				('progress', lambda: job.record_progress(1, 99)),
				('succeed', lambda: job.succeed(1)),
				('fail', lambda: job.fail(1, 'late', 'late')),
			):
				with pytest.raises(GenerationAttemptSupersededError):
					change()
				rejected.append(name)
			await session.rollback()
		return rejected

	assert asyncio.run(stale_attempt()) == ['progress', 'succeed', 'fail']
	assert _job(db, generation_id)[:3] == ('succeeded', 2, 100)
	assert _count(db, "SELECT count(*) FROM blog_posts WHERE content LIKE '%attempt 2'") == 1


def test_job_abandoned_three_times_fails_on_the_next_delivery(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api)

	async def crash_three_times() -> None:
		for _ in range(3):
			handler = FakeHandler(GenerationKind.BLOG)
			handler.block = True
			worker = _worker(
				session_factory,
				[handler],
				visibility_timeout=timedelta(seconds=1),
				visibility_extension_interval=timedelta(milliseconds=200),
			)
			processing = asyncio.create_task(worker.process_next_message())
			await handler.started.wait()
			processing.cancel()
			await asyncio.gather(processing, return_exceptions=True)
			await asyncio.sleep(1.2)
		assert await _worker(
			session_factory, [FakeHandler(GenerationKind.BLOG)]
		).process_next_message()

	asyncio.run(crash_three_times())

	status, attempt, _, error_code, error_message = _job(db, generation_id)
	assert (status, attempt, error_code) == ('failed', 4, 'attempts_exhausted')
	assert error_message
	assert _queue_length(db) == 0


# endregion

# region S2: transient and permanent failures, redelivery after commit


def test_transient_failures_are_retried_with_the_same_generation_id(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api)
	handler = FakeHandler(
		GenerationKind.BLOG,
		outcomes=[
			RetryableGenerationError('timeout', 'タイムアウトしました'),
			RuntimeError('boom'),
		],
	)
	worker = _worker(session_factory, [handler])

	async def drain() -> None:
		while await worker.process_next_message():
			pass

	asyncio.run(drain())

	assert handler.attempts == [1, 2, 3]
	assert _job(db, generation_id)[:2] == ('succeeded', 3)
	assert _count(db, 'SELECT count(*) FROM blog_posts') == 1
	assert _queue_length(db) == 0


def test_transient_failure_on_every_attempt_fails_with_a_reason(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	pdf_id, generation_id = _accept(pdf_api)
	handler = FakeHandler(
		GenerationKind.BLOG,
		outcomes=[RetryableGenerationError('timeout', 'タイムアウトしました')] * 3,
	)
	worker = _worker(session_factory, [handler])

	async def drain() -> None:
		while await worker.process_next_message():
			pass

	asyncio.run(drain())

	assert handler.attempts == [1, 2, 3]
	assert _job(db, generation_id)[0] == 'failed'
	assert _job(db, generation_id)[3:] == ('timeout', 'タイムアウトしました')
	assert _queue_length(db) == 0
	blog = next(
		item
		for item in pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json()['generations']
		if item['kind'] == 'blog'
	)
	assert (blog['status'], blog['error_message']) == ('failed', 'タイムアウトしました')


def test_permanent_failure_is_not_retried(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api)
	handler = FakeHandler(
		GenerationKind.BLOG,
		outcomes=[PermanentGenerationError('no_text', '本文を読み取れませんでした')],
	)
	worker = _worker(session_factory, [handler])

	async def drain() -> None:
		while await worker.process_next_message():
			pass

	asyncio.run(drain())

	assert handler.attempts == [1]
	# The progress it reached before failing is kept.
	assert _job(db, generation_id) == ('failed', 1, 50, 'no_text', '本文を読み取れませんでした')
	assert _queue_length(db) == 0


def test_kind_without_a_handler_fails_permanently(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_, generation_id = _accept(pdf_api, 'translation')

	assert asyncio.run(
		_worker(session_factory, [FakeHandler(GenerationKind.BLOG)]).process_next_message()
	)

	assert _job(db, generation_id)[0] == 'failed'
	assert _job(db, generation_id)[3] == 'handler_unavailable'
	assert _queue_length(db) == 0


def test_enabling_and_stopping_in_order_keeps_accepted_jobs(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	current_user: CurrentUser,
) -> None:
	"""The rollout order of #170 (terraform/README.md): the worker takes the kinds on before the
	API accepts them, and the API stops accepting before the worker drops them. Until the worker
	drops them it finishes what was accepted, queued or waiting to retry, so nothing fails for
	want of a handler."""
	pdf_id = pdf_api.post(
		'/api/v1/pdfs', files={'file': ('paper.pdf', pdf_samples.text_pdf(), 'application/pdf')}
	).json()['pdf_id']
	jobs_path = f'/api/v1/pdfs/{pdf_id}/jobs'
	blog = FakeHandler(GenerationKind.BLOG, [RetryableGenerationError('timeout', 'try again')])
	worker = _worker(session_factory, [blog, FakeHandler(GenerationKind.TRANSLATION)])

	# --------------------------------------------------------------
	# 1. The worker is ready, but the API accepts nothing yet
	# --------------------------------------------------------------
	current_user.enabled_kinds = frozenset()
	assert pdf_api.post(jobs_path, json={'kind': 'translation'}).status_code == 503
	assert _queue_length(db) == 0

	# --------------------------------------------------------------
	# 2. The API accepts both kinds; one job waits to retry, the other waits in the queue
	# --------------------------------------------------------------
	current_user.enabled_kinds = frozenset(GenerationKind)
	retrying_id = pdf_api.post(jobs_path, json={'kind': 'blog'}).json()['generation_id']
	queued_id = pdf_api.post(jobs_path, json={'kind': 'translation'}).json()['generation_id']
	assert asyncio.run(worker.process_next_message())
	assert _job(db, retrying_id)[:2] == ('running', 1)
	assert _job(db, queued_id)[0] == 'queued'

	# --------------------------------------------------------------
	# 3. The API stops accepting first; the worker still finishes both
	# --------------------------------------------------------------
	current_user.enabled_kinds = frozenset()
	other_pdf_id = pdf_api.post(
		'/api/v1/pdfs', files={'file': ('other.pdf', pdf_samples.text_pdf(), 'application/pdf')}
	).json()['pdf_id']
	assert (
		pdf_api.post(f'/api/v1/pdfs/{other_pdf_id}/jobs', json={'kind': 'blog'}).status_code == 503
	)

	async def drain() -> None:
		while await worker.process_next_message():
			pass

	asyncio.run(drain())

	assert _job(db, retrying_id)[:2] == ('succeeded', 2)
	assert _job(db, queued_id)[:2] == ('succeeded', 1)
	# Nothing is left, so the worker may now drop the kinds.
	assert _queue_length(db) == 0
	assert (
		_count(db, "SELECT count(*) FROM generation_jobs WHERE status IN ('queued', 'running')")
		== 0
	)


@pytest.mark.parametrize(
	('kind', 'output_sql'),
	[
		('blog', 'SELECT count(*) FROM blog_posts'),
		(
			'translation',
			'SELECT count(*) FROM translated_documents',
		),
	],
)
def test_redelivery_after_commit_does_not_commit_again(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	kind: str,
	output_sql: str,
) -> None:
	pdf_id, generation_id = _accept(pdf_api, kind)
	handler = FakeHandler(GenerationKind(kind))
	worker = _worker(session_factory, [handler])

	assert asyncio.run(worker.process_next_message())
	# The same message arrives once more, as if redelivered right after the commit.
	with db.cursor() as cur:
		cur.execute(
			"SELECT pgmq.send('generation', %s::jsonb)",
			(f'{{"pdf_id": "{pdf_id}", "kind": "{kind}", "generation_id": "{generation_id}"}}',),
		)
	assert asyncio.run(worker.process_next_message())

	assert handler.attempts == [1]
	assert _job(db, generation_id)[:2] == ('succeeded', 1)
	assert _count(db, output_sql) == 1
	assert _queue_length(db) == 0


def test_translation_worker_stores_private_pdf(
	pdf_api: TestClient,
	session_factory: async_sessionmaker[AsyncSession],
	private_bucket: S3StorageConfig,
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	pdf_id, _ = _accept(pdf_api, 'translation')

	async def translate(
		self: LayoutTranslationHandler, source: Path, work: Path, report_progress: ProgressReporter
	) -> Path:
		assert source.read_bytes().startswith(b'%PDF')
		path = work / 'translated.pdf'
		with pymupdf.open(source) as original, pymupdf.open() as translated:
			page = translated.new_page(width=original[0].rect.width, height=original[0].rect.height)
			page.insert_text((72, 72), '日本語の本文', fontname='japan')
			translated.save(path)
		return path

	monkeypatch.setattr(LayoutTranslationHandler, 'translate', translate)
	handler = LayoutTranslationHandler(S3UploadedPdfStorageRepository(private_bucket), '', '', '')
	assert asyncio.run(_worker(session_factory, [handler]).process_next_message())

	response = pdf_api.get(f'/api/v1/pdfs/{pdf_id}/artifacts/layout_translation/download')
	assert response.status_code == 200
	download = httpx.get(response.json()['url'])
	assert download.status_code == 200
	with pymupdf.open(stream=download.content) as document:
		assert '日本語の本文' in document[0].get_text()


def test_out_of_range_progress_does_not_corrupt_the_job(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	pdf_id, generation_id = _accept(pdf_api)
	worker = _worker(session_factory, [FakeHandler(GenerationKind.BLOG, progress=101)])

	async def drain() -> None:
		while await worker.process_next_message():
			pass

	asyncio.run(drain())

	# The bad report is rejected like any handler failure; the stored progress stays valid.
	status, attempt, progress, error_code, _ = _job(db, generation_id)
	assert (status, attempt, error_code) == ('failed', 3, 'unexpected')
	assert progress == 0
	assert pdf_api.get(f'/api/v1/pdfs/{pdf_id}').status_code == 200


def test_visibility_extension_stops_before_the_block_returns(
	pdf_api: TestClient, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	"""Otherwise a late visibility extension could overwrite the retry delay set right after."""
	_, generation_id = _accept(pdf_api)
	running_attempt_service = RunningGenerationAttemptService(
		generation_job_unit_of_work=lambda: PostgresGenerationJobUnitOfWork(
			session_factory=session_factory
		),
		visibility_timeout=timedelta(seconds=30),
		visibility_extension_interval=timedelta(milliseconds=10),
	)

	async def leftover_tasks() -> list[asyncio.Task]:
		# Attempt 1 owns the job, so the extension keeps running until it is stopped.
		async with session_factory() as session:
			repository = PostgresGenerationJobRepository(session)
			job = await repository.lock(uuid.UUID(generation_id))
			assert job is not None
			job.begin_attempt(1)
			await repository.save(job)
			await session.commit()
		async with running_attempt_service.extend_visibility_while_running(
			msg_id=1, job_id=uuid.UUID(generation_id), attempt=1
		):
			await asyncio.sleep(0.05)
		return [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]

	assert asyncio.run(leftover_tasks()) == []


# endregion

# region S1, S2 (#135): the worker as an HTTP service


class WorkerServiceSetup:
	"""What the worker app uses in place of its real drain use case and shared token."""

	def __init__(self) -> None:
		self.use_case: DrainGenerationQueueUseCase | None = None
		self.token = WORKER_TOKEN


@pytest.fixture
def worker_service() -> Iterator[WorkerServiceSetup]:
	setup = WorkerServiceSetup()
	worker_app.dependency_overrides[get_drain_generation_queue_use_case] = lambda: setup.use_case
	worker_app.dependency_overrides[get_auth_config] = lambda: AuthConfig(
		generation_worker_token=setup.token
	)
	yield setup
	worker_app.dependency_overrides.clear()


def test_authorized_run_drains_every_queued_job(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	worker_service: WorkerServiceSetup,
	caplog: pytest.LogCaptureFixture,
) -> None:
	generation_ids = [_accept(pdf_api)[1] for _ in range(2)]
	handler = FakeHandler(GenerationKind.BLOG)
	worker_service.use_case = _worker(session_factory, [handler])

	response = TestClient(worker_app).post(RUN_PATH, headers=AUTHORIZED)

	assert response.status_code == 200
	assert response.json() == {'processed_messages': 2, 'stop_reason': 'queue_empty'}
	assert handler.attempts == [1, 1]
	assert [_job(db, generation_id)[:3] for generation_id in generation_ids] == [
		('succeeded', 1, 100)
	] * 2
	assert _count(db, 'SELECT count(*) FROM blog_posts') == 2
	assert _queue_length(db) == 0
	assert WORKER_TOKEN not in response.text
	assert WORKER_TOKEN not in caplog.text


def test_run_on_an_empty_queue_ends_at_once(
	session_factory: async_sessionmaker[AsyncSession], worker_service: WorkerServiceSetup
) -> None:
	handler = FakeHandler(GenerationKind.BLOG)
	worker_service.use_case = _worker(session_factory, [handler])

	response = TestClient(worker_app).post(RUN_PATH, headers=AUTHORIZED)

	assert response.status_code == 200
	assert response.json() == {'processed_messages': 0, 'stop_reason': 'queue_empty'}
	assert handler.attempts == []


@pytest.mark.parametrize(
	'headers',
	[{}, {'Authorization': 'Bearer wrong-token'}, {'Authorization': f'Basic {WORKER_TOKEN}'}],
	ids=['missing', 'mismatched', 'not_bearer'],
)
def test_run_without_the_shared_token_is_refused(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	worker_service: WorkerServiceSetup,
	headers: dict[str, str],
) -> None:
	_, generation_id = _accept(pdf_api)
	handler = FakeHandler(GenerationKind.BLOG)
	worker_service.use_case = _worker(session_factory, [handler])

	response = TestClient(worker_app).post(RUN_PATH, headers=headers)

	assert response.status_code == 401
	assert WORKER_TOKEN not in response.text
	assert handler.attempts == []
	assert _job(db, generation_id)[:2] == ('queued', 0)
	assert _queue_length(db) == 1


def test_run_is_refused_while_no_token_is_configured(
	session_factory: async_sessionmaker[AsyncSession], worker_service: WorkerServiceSetup
) -> None:
	handler = FakeHandler(GenerationKind.BLOG)
	worker_service.use_case = _worker(session_factory, [handler])
	worker_service.token = ''

	response = TestClient(worker_app).post(RUN_PATH, headers={'Authorization': 'Bearer '})

	assert response.status_code == 503
	assert handler.attempts == []


def test_run_ends_at_its_time_budget_and_a_later_run_recovers_the_job(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	worker_service: WorkerServiceSetup,
) -> None:
	_, generation_id = _accept(pdf_api)
	slow = FakeHandler(GenerationKind.BLOG, duration=timedelta(seconds=30))
	worker_service.use_case = _worker(
		session_factory,
		[slow],
		visibility_timeout=timedelta(seconds=1),
		visibility_extension_interval=timedelta(milliseconds=200),
		time_budget=timedelta(seconds=1),
	)
	client = TestClient(worker_app)

	started = time.monotonic()
	response = client.post(RUN_PATH, headers=AUTHORIZED)

	assert response.status_code == 200
	assert response.json() == {'processed_messages': 0, 'stop_reason': 'time_budget_reached'}
	assert time.monotonic() - started < 10
	assert slow.attempts == [1]
	assert _job(db, generation_id)[:2] == ('running', 1)

	# Once the cut-off attempt's message is visible again, the next run takes it over.
	time.sleep(1.5)
	worker_service.use_case = _worker(session_factory, [FakeHandler(GenerationKind.BLOG)])
	response = client.post(RUN_PATH, headers=AUTHORIZED)

	assert response.json() == {'processed_messages': 1, 'stop_reason': 'queue_empty'}
	assert _job(db, generation_id)[:3] == ('succeeded', 2, 100)
	assert _count(db, "SELECT count(*) FROM blog_posts WHERE content LIKE '%attempt 2'") == 1


def test_client_disconnect_does_not_stop_the_run(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	worker_service: WorkerServiceSetup,
) -> None:
	_, generation_id = _accept(pdf_api)
	handler = FakeHandler(GenerationKind.BLOG, duration=timedelta(seconds=2))
	worker_service.use_case = _worker(session_factory, [handler])
	listener = socket.socket()
	listener.bind(('127.0.0.1', 0))
	url = f'http://127.0.0.1:{listener.getsockname()[1]}{RUN_PATH}'

	async def scenario() -> str:
		server = uvicorn.Server(uvicorn.Config(worker_app, log_level='warning'))
		serving = asyncio.create_task(server.serve(sockets=[listener]))
		while not server.started:
			await asyncio.sleep(0.05)
		# The caller gives up long before the handler finishes, like pg_net's request timeout.
		with pytest.raises(httpx.ReadTimeout):
			async with httpx.AsyncClient() as client:
				await client.post(url, headers=AUTHORIZED, timeout=0.5)
		for _ in range(100):
			status = _job(db, generation_id)[0]
			if status != 'running':
				break
			await asyncio.sleep(0.1)
		server.should_exit = True
		await serving
		return status

	assert asyncio.run(scenario()) == 'succeeded'
	assert handler.attempts == [1]
	assert _queue_length(db) == 0


# endregion

# region Launch configuration


def test_render_worker_definition_is_removed() -> None:
	assert not (REPO_ROOT / 'deploy' / 'render-worker.yaml').exists()


def test_render_blueprint_does_not_create_a_paid_worker() -> None:
	blueprint = yaml.safe_load((REPO_ROOT / 'render.yaml').read_text())

	assert all(service['type'] != 'worker' for service in blueprint['services'])


def test_compose_runs_the_worker_service_from_the_api_image() -> None:
	compose = yaml.safe_load((REPO_ROOT / 'docker-compose.yml').read_text())

	api, worker = compose['services']['api'], compose['services']['worker']
	assert worker['build'] == api['build']
	assert (
		'uv run --extra layout-translation uvicorn worker:app --host 0.0.0.0 --port 8080'
		in worker['command']
	)
	assert worker['ports'] == ['8002:8080']
	assert worker['environment']['GENERATION_WORKER_TOKEN']
	assert 'GENERATION_WORKER_TOKEN' not in api['environment']


def test_cloud_build_deploys_the_api_and_the_worker_from_one_image(tmp_path: Path) -> None:
	"""Runs the deploy step as Cloud Build would (#137), with a gcloud that records its calls."""
	build = yaml.safe_load((REPO_ROOT / 'cloudbuild.yaml').read_text())
	deploy = build['steps'][-1]
	values = {
		**build['substitutions'],
		'_DEPLOY': 'true',
		'PROJECT_ID': 'jaxiv-test',
		'COMMIT_SHA': 'abc123',
	}
	# Cloud Build replaces ${NAME} and $NAME with their values, then $$ with $, before the step runs.
	script = deploy['args'][-1]
	for name, value in values.items():
		script = re.sub(rf'(?<!\$)\$(\{{{name}\}}|{name}\b)', value, script)
	script = script.replace('$$', '$')
	calls = tmp_path / 'gcloud-calls'
	fake_gcloud = tmp_path / 'bin' / 'gcloud'
	fake_gcloud.parent.mkdir()
	fake_gcloud.write_text(f'#!/bin/sh\necho "$@" >> {calls}\n')
	fake_gcloud.chmod(0o755)

	subprocess.run(
		[deploy['entrypoint'], *deploy['args'][:-1], script],
		env={**os.environ, 'PATH': f'{fake_gcloud.parent}:{os.environ["PATH"]}'},
		check=True,
	)

	image = 'asia-northeast1-docker.pkg.dev/jaxiv-test/jaxiv-images/backend:abc123'
	assert calls.read_text().splitlines() == [
		f'run services update {service} --image={image} --region=asia-northeast1'
		' --project=jaxiv-test --quiet'
		for service in ('jaxiv-backend', 'jaxiv-worker')
	]


def test_worker_service_process_starts_and_answers_runs(
	database_url: str, session_factory: object
) -> None:
	listener = socket.socket()
	listener.bind(('127.0.0.1', 0))
	port = listener.getsockname()[1]
	listener.close()
	process = subprocess.Popen(
		['uv', 'run', 'uvicorn', 'worker:app', '--host', '127.0.0.1', '--port', str(port)],
		cwd=REPO_ROOT / 'backend',
		env={**os.environ, 'POSTGRES_URL': database_url, 'GENERATION_WORKER_TOKEN': WORKER_TOKEN},
		stdout=subprocess.PIPE,
		stderr=subprocess.STDOUT,
		text=True,
	)
	url = f'http://127.0.0.1:{port}{RUN_PATH}'
	try:
		for _ in range(150):
			try:
				refused = httpx.post(url)
				break
			except httpx.ConnectError:
				time.sleep(0.2)
		assert refused.status_code == 401
		response = httpx.post(url, headers=AUTHORIZED, timeout=30)
		assert response.status_code == 200
		assert response.json() == {'processed_messages': 0, 'stop_reason': 'queue_empty'}
		# Cloud Run stops an instance with SIGTERM; uvicorn shuts down and then re-raises it.
		process.send_signal(signal.SIGTERM)
		output, _ = process.communicate(timeout=15)
		assert 'Application shutdown complete' in output
		assert WORKER_TOKEN not in output
	finally:
		process.kill()


# endregion


def test_pdf_blog_retry_publishes_one_private_article_and_one_index_revision(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	private_bucket: S3StorageConfig,
	current_user: CurrentUser,
) -> None:
	from unittest.mock import AsyncMock

	from qdrant_client import QdrantClient

	from domain.entities.chat import ChatMessage
	from domain.entities.figure import FigureWithEmbedding
	from domain.entities.pdf_paper import PdfPaperMetadata
	from domain.entities.text_chunk import TextChunkWithEmbedding
	from domain.gateways import IPdfBlogPostGenerator, IPdfChunkAnalyzer, IPdfFigureAnalyzer
	from domain.gateways.i_chat_llm_gateway import (
		LLMStreamEvent,
		LLMTextDelta,
		LLMToolUse,
		ToolDefinition,
	)
	from domain.value_objects.embedding import Embedding
	from infrastructure.dependencies import (
		get_figure_chunk_repository,
		get_gemini_chat_llm,
		get_query_embedding_gateway,
		get_text_chunk_repository,
	)
	from infrastructure.generation.pdf_blog import PdfBlogHandler
	from infrastructure.qdrant.qdrant_figure_chunk_repository import QdrantFigureChunkRepository
	from infrastructure.qdrant.qdrant_text_chunk_repository import QdrantTextChunkRepository

	pdf_id, job_id = _accept(pdf_api)
	vector = Embedding([1.0] + [0.0] * 767)
	attempt = 0

	async def analyze(pdf: Path, images: Path) -> list[FigureWithEmbedding]:
		nonlocal attempt
		attempt += 1
		assert pdf.read_bytes().startswith(b'%PDF')
		path = images / 'figure.png'
		path.write_bytes(b'figure bytes')
		return [
			FigureWithEmbedding(
				image_path=path,
				caption=f'attempt {attempt}',
				figure_number=1,
				page_number=1,
				image_embeddings=vector,
				caption_embeddings=vector,
			)
		]

	figure_analyzer = AsyncMock(spec=IPdfFigureAnalyzer)
	figure_analyzer.analyze_figures.side_effect = analyze
	chunk_analyzer = AsyncMock(spec=IPdfChunkAnalyzer)
	chunk_analyzer.analyze_chunks.return_value = [
		TextChunkWithEmbedding(text='private indexed text', page_number=1, embeddings=vector)
	]
	generator = AsyncMock(spec=IPdfBlogPostGenerator)
	generator.generate_from_pdf.side_effect = [
		RetryableGenerationError('timeout', 'try again'),
		(PdfPaperMetadata(title='Private blog'), '![figure](https://private-figure.invalid/0.png)'),
	]
	text_index = QdrantTextChunkRepository(QdrantClient(':memory:'))
	figure_index = QdrantFigureChunkRepository(QdrantClient(':memory:'))
	text_index.ensure_collection()
	figure_index.ensure_collection()
	query_embedding = AsyncMock()
	query_embedding.embed_query.return_value = vector
	app = pdf_api.app
	assert isinstance(app, FastAPI)
	app.dependency_overrides[get_text_chunk_repository] = lambda: text_index
	app.dependency_overrides[get_figure_chunk_repository] = lambda: figure_index
	app.dependency_overrides[get_query_embedding_gateway] = lambda: query_embedding

	handler = PdfBlogHandler(
		storage=S3UploadedPdfStorageRepository(private_bucket),
		generator=generator,
		chunk_analyzer=chunk_analyzer,
		figure_analyzer=figure_analyzer,
		text_index=text_index,
		figure_index=figure_index,
	)
	worker = _worker(session_factory, [handler])
	owner = current_user.user_id

	assert asyncio.run(worker.process_next_message())
	assert pdf_api.get(f'/api/v1/blog/{pdf_id}').status_code == 404
	assert asyncio.run(worker.process_next_message())
	assert not asyncio.run(worker.process_next_message())
	assert _job(db, job_id)[:3] == ('succeeded', 2, 100)
	assert _count(db, 'SELECT count(*) FROM blog_posts') == 1

	detail = pdf_api.get(f'/api/v1/blog/{pdf_id}')
	assert detail.status_code == 200
	article = detail.json()
	assert article['paper_id'] == pdf_id
	assert article['title'] == 'Private blog'
	assert 'private-figure.invalid' not in article['content']
	assert httpx.get(article['source_url']).content.startswith(b'%PDF')
	image = pdf_api.post(f'/api/v1/blog/{pdf_id}/rag/image', json={'query': 'figure'}).json()
	assert [item['caption'] for item in image['items']] == ['attempt 2']
	image_url = image['items'][0]['image_url']
	assert httpx.get(image_url).content == b'figure bytes'
	assert httpx.get(image_url.split('?')[0]).status_code in {400, 401, 403, 404}
	text = pdf_api.post(f'/api/v1/blog/{pdf_id}/rag/text', json={'query': 'text'}).json()
	assert [chunk['text'] for chunk in text['chunks']] == ['private indexed text']
	assert pdf_api.get('/api/v1/blog/my').json()['items'] == []
	assert [item['pdf_id'] for item in pdf_api.get('/api/v1/pdfs').json()['items']] == [pdf_id]
	assert asyncio.run(figure_index.query_global(vector)) == []

	class ChatModel:
		async def stream(
			self, messages: list[ChatMessage], tools: list[ToolDefinition], system_prompt: str
		) -> AsyncIterator[LLMStreamEvent]:
			if len(messages) == 1:
				yield LLMToolUse(id='text', name='textSearch', input={'query': 'text'})
				yield LLMToolUse(id='image', name='imageSearch', input={'query': 'figure'})
			else:
				yield LLMTextDelta(text='Found the paper.')

	app.dependency_overrides[get_gemini_chat_llm] = ChatModel
	chat = pdf_api.post(f'/api/v1/chat/paper/{pdf_id}', json={'message': 'Find the figure'})
	assert chat.status_code == 200
	events = [
		json.loads(line.removeprefix('data: '))
		for line in chat.text.splitlines()
		if line.startswith('data: ')
	]
	tool_results = {
		block['name']: block['content']
		for event in events
		if (block := event.get('block')) and block.get('type') == 'tool_result'
	}
	chat_text = tool_results['textSearch']['chunks'][0]
	citation_id = chat_text.pop('citation_id')
	assert uuid.UUID(hex=citation_id).hex == citation_id
	assert tool_results['textSearch'] == text
	chat_figure = tool_results['imageSearch']['items'][0]
	assert chat_figure['caption'] == 'attempt 2'
	assert uuid.UUID(hex=chat_figure['citation_id']).hex == chat_figure['citation_id']
	assert chat_figure['citation_id'] != citation_id
	assert 'image_url' not in chat_figure
	thread_id = next(event['thread_id'] for event in events if event['type'] == 'thread_id')
	saved = pdf_api.get(f'/api/v1/chat/threads/{thread_id}').json()
	assert citation_id in json.dumps(saved['messages'])
	assert 'X-Amz-Signature' not in json.dumps(saved['messages'])
	wrong_paper = pdf_api.post(
		'/api/v1/chat/paper/1706.03762', json={'message': 'Other paper', 'thread_id': thread_id}
	)
	assert '"type":"error"' in wrong_paper.text
	assert thread_id in wrong_paper.text
	assert 'tool_result' not in wrong_paper.text

	for denied in (uuid.uuid4(), None):
		current_user.user_id = denied
		assert pdf_api.get(f'/api/v1/blog/{pdf_id}').status_code == 404
		assert (
			pdf_api.post(f'/api/v1/blog/{pdf_id}/rag/image', json={'query': 'figure'}).status_code
			== 404
		)
		assert (
			pdf_api.post(f'/api/v1/blog/{pdf_id}/rag/text', json={'query': 'text'}).status_code
			== 404
		)
	current_user.user_id = uuid.uuid4()
	denied_chat = pdf_api.post(f'/api/v1/chat/paper/{pdf_id}', json={'message': 'Find the figure'})
	assert 'tool_result' not in denied_chat.text
	assert 'private indexed text' not in denied_chat.text
	current_user.user_id = owner


def test_arxiv_and_queue_admission_share_capacity_during_worker_retry(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	current_user: CurrentUser,
	tmp_path: Path,
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	"""An arXiv blog generation holds the user's admission while it generates, so a queue request
	made meanwhile is judged after it; a job retried by the worker is not charged again. The
	month's articles count too. (#185 moved this check off the retired PDF upload endpoint.)"""
	from unittest.mock import AsyncMock, MagicMock

	from pydantic import HttpUrl

	from domain.entities.arxiv import ArxivPaperMetadata
	from domain.gateways import (
		IArxivSourceFetcher,
		IBlogPostGenerator,
		IImageEmbedder,
		IPdfChunkAnalyzer,
	)
	from domain.repositories import IFigureStorageRepository
	from domain.value_objects import ArxivPaperId
	from infrastructure.dependencies import (
		get_arxiv_source_fetcher,
		get_auth_user,
		get_blog_post_generator,
		get_figure_chunk_repository,
		get_figure_storage_repository,
		get_image_embedder,
		get_pdf_chunk_analyzer,
		get_required_auth_user,
		get_text_chunk_repository,
	)

	pdf_id, job_id = _accept(pdf_api)
	with db.cursor() as cur:
		cur.execute(
			"""INSERT INTO blogpostcontentmodel (id, paper_id, content, user_id, created_at, updated_at)
			SELECT gen_random_uuid(), 'prior-' || n, '', %s, now(), now()
			FROM generate_series(1, 8) AS n""",
			(str(current_user.user_id),),
		)

	monkeypatch.setenv('OUTPUT_DIR', str(tmp_path))
	paper_id = ArxivPaperId('2401.00001')
	fetcher = MagicMock(spec=IArxivSourceFetcher)
	fetcher.fetch_paper_metadata.return_value = ArxivPaperMetadata(
		paper_id=paper_id,
		title='Queued after arXiv',
		summary='',
		published_date=datetime(2024, 1, 1, tzinfo=UTC),
		authors=[],
		source_url=HttpUrl('https://arxiv.org/pdf/2401.00001'),
	)
	fetcher.fetch_tex_source.side_effect = lambda paper_id, output_dir: (
		Path(output_dir, paper_id.root).mkdir(parents=True, exist_ok=True)
	)
	storage = AsyncMock(spec=IFigureStorageRepository)
	storage.upload_figures.return_value = {}
	chunk_analyzer = AsyncMock(spec=IPdfChunkAnalyzer)
	chunk_analyzer.analyze_chunks_from_url.return_value = []
	image_embedder = AsyncMock(spec=IImageEmbedder)
	image_embedder.embed_images.return_value = []
	generator = AsyncMock(spec=IBlogPostGenerator)
	app = pdf_api.app
	assert isinstance(app, FastAPI)
	# The arXiv endpoint also serves signed-out readers; here it is the signed-in test user.
	app.dependency_overrides[get_auth_user] = app.dependency_overrides[get_required_auth_user]
	app.dependency_overrides[get_arxiv_source_fetcher] = lambda: fetcher
	app.dependency_overrides[get_blog_post_generator] = lambda: generator
	app.dependency_overrides[get_figure_storage_repository] = lambda: storage
	app.dependency_overrides[get_pdf_chunk_analyzer] = lambda: chunk_analyzer
	app.dependency_overrides[get_image_embedder] = lambda: image_embedder
	app.dependency_overrides[get_text_chunk_repository] = lambda: AsyncMock()
	app.dependency_overrides[get_figure_chunk_repository] = lambda: AsyncMock()
	handler = FakeHandler(GenerationKind.BLOG, [RetryableGenerationError('timeout', 'retry'), None])
	worker = _worker(session_factory, [handler])

	async def scenario() -> tuple[httpx.Response, httpx.Response]:
		arxiv_started = asyncio.Event()
		release_arxiv = asyncio.Event()

		async def generate(**_: object) -> str:
			arxiv_started.set()
			await release_arxiv.wait()
			return '# Queued after arXiv'

		generator.generate.side_effect = generate
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
			arxiv = asyncio.create_task(client.post(f'/api/v1/blog/arxiv/{paper_id.root}'))
			await asyncio.wait_for(arxiv_started.wait(), timeout=5)
			queued = asyncio.create_task(
				client.post(f'/api/v1/pdfs/{pdf_id}/jobs', json={'kind': 'translation'})
			)
			try:
				assert await worker.process_next_message()
				assert await worker.process_next_message()
			finally:
				release_arxiv.set()
			return await arxiv, await queued

	arxiv, queued = asyncio.run(scenario())
	assert arxiv.status_code == 200
	assert queued.status_code == 429
	assert queued.json()['detail'] == {'reason': 'limit_exceeded', 'monthly': 10}
	assert _job(db, job_id)[:3] == ('succeeded', 2, 100)
	assert _count(db, 'SELECT count(*) FROM generation_jobs') == 1
	assert pdf_api.get('/api/v1/blog/my/generation-count').json()['monthly'] == 10


# region #185: the retired PDF upload endpoints


@pytest.mark.parametrize('path', ['/api/v1/blog/pdf', '/api/v1/blog/pdf/stream'])
def test_retired_pdf_upload_endpoints_store_and_charge_nothing(
	pdf_api: TestClient, db: PgConnection, path: str
) -> None:
	tables = ('documents', 'generation_jobs', 'blogpostcontentmodel', 'pgmq.q_generation')
	before = [_count(db, f'SELECT count(*) FROM {table}') for table in tables]
	monthly = pdf_api.get('/api/v1/blog/my/generation-count').json()['monthly']

	response = pdf_api.post(
		path, files={'file': ('paper.pdf', pdf_samples.text_pdf(), 'application/pdf')}
	)

	assert response.status_code in {404, 405}
	assert [_count(db, f'SELECT count(*) FROM {table}') for table in tables] == before
	assert pdf_api.get('/api/v1/blog/my/generation-count').json()['monthly'] == monthly
	app = pdf_api.app
	assert isinstance(app, FastAPI)
	assert path not in app.openapi()['paths']


def test_legacy_pdf_article_stays_owner_only_with_its_original_and_figures(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser
) -> None:
	"""An article made by the retired endpoint, with no registered PDF, still opens for its owner
	only, keeping its links to the original and the figures."""
	paper_id = f'pdf-{uuid.uuid4().hex}'
	source_url = f'https://figures.example/{paper_id}/source.pdf'
	figure_url = f'https://figures.example/{paper_id}/figure-1.png'
	owner = current_user.user_id
	with db.cursor() as cur:
		cur.execute(
			"""INSERT INTO blogpostcontentmodel
				(id, paper_id, content, title, source_url, source_type, user_id, created_at, updated_at)
			VALUES (gen_random_uuid(), %s, %s, 'Legacy PDF', %s, 'pdf', %s, now(), now())""",
			(paper_id, f'# Legacy PDF\n\n![Figure 1]({figure_url})', source_url, str(owner)),
		)

	article = pdf_api.get(f'/api/v1/blog/{paper_id}')
	assert article.status_code == 200
	assert article.json()['source_url'] == source_url
	assert figure_url in article.json()['content']
	assert pdf_api.get(f'/api/v1/pdfs/{paper_id}').status_code == 404

	current_user.user_id = uuid.uuid4()
	assert pdf_api.get(f'/api/v1/blog/{paper_id}').status_code == 404
	current_user.user_id = owner


# endregion


# region S1-S3 (#136): wake-up from Supabase pg_cron
# pg_net's background worker serves only the `postgres` database, so in these throwaway databases
# a request the wake-up makes stays in net.http_request_queue: the tests read what it would send.
# The local-stack tests (tests/local_stack) check the actual 1-minute ticks and HTTP calls.


def _register_worker_secrets(db: PgConnection, base_url: str = WORKER_BASE_URL) -> None:
	with db.cursor() as cur:
		cur.execute("SELECT vault.create_secret(%s, 'generation_worker_base_url')", (base_url,))
		cur.execute("SELECT vault.create_secret(%s, 'generation_worker_token')", (WORKER_TOKEN,))


def _request_run(db: PgConnection) -> int | None:
	"""Run the wake-up as a pg_cron tick does; the pg_net request ID, if it made one."""
	with db.cursor() as cur:
		cur.execute(f'SELECT {WAKEUP}')
		row = cur.fetchone()
	return row[0] if row is not None else None


def _queued_requests(db: PgConnection) -> list[tuple]:
	with db.cursor() as cur:
		cur.execute(
			'SELECT method, url, headers, timeout_milliseconds FROM net.http_request_queue'
			' ORDER BY id'
		)
		return cur.fetchall()


def _generation_data(db: PgConnection) -> tuple[int, ...]:
	return tuple(
		_count(db, f'SELECT count(*) FROM {table}')
		for table in (
			'pgmq.q_generation',
			'documents',
			'generation_jobs',
			'blog_posts',
			'translated_documents',
		)
	)


def test_wakeup_on_an_empty_queue_requests_no_run(pdf_api: TestClient, db: PgConnection) -> None:
	_register_worker_secrets(db)

	assert _request_run(db) is None
	assert _queued_requests(db) == []


def test_wakeup_requests_one_authorized_run_while_messages_are_ready(
	pdf_api: TestClient, db: PgConnection
) -> None:
	_accept(pdf_api)
	_accept(pdf_api)
	_register_worker_secrets(db)

	assert _request_run(db) is not None

	# One run drains every message. pg_net only wakes it: it stops waiting after 30 s.
	assert _queued_requests(db) == [
		(
			'POST',
			f'{WORKER_BASE_URL}{RUN_PATH}',
			# pg_net adds the content type of its default `{}` body.
			{'Content-Type': 'application/json', 'Authorization': f'Bearer {WORKER_TOKEN}'},
			30_000,
		)
	]
	with db.cursor() as cur:
		cur.execute(f"SELECT pg_get_functiondef('{WAKEUP}'::regprocedure)")
		row = cur.fetchone()
	assert row is not None
	assert WORKER_TOKEN not in row[0]


def test_wakeup_skips_messages_hidden_by_a_running_attempt_or_a_retry_delay(
	pdf_api: TestClient, db: PgConnection
) -> None:
	_accept(pdf_api)
	_register_worker_secrets(db)
	with db.cursor() as cur:
		cur.execute("SELECT pgmq.set_vt('generation', msg_id, 30) FROM pgmq.q_generation")

	assert _request_run(db) is None

	with db.cursor() as cur:
		cur.execute("SELECT pgmq.set_vt('generation', msg_id, 0) FROM pgmq.q_generation")

	assert _request_run(db) is not None
	assert len(_queued_requests(db)) == 1


def test_wakeup_without_its_vault_secrets_fails_and_sends_nothing(
	pdf_api: TestClient, db: PgConnection
) -> None:
	_accept(pdf_api)

	with pytest.raises(errors.NoDataFound):
		_request_run(db)
	assert _queued_requests(db) == []


@pytest.mark.parametrize('role', ['anon', 'authenticated'])
def test_client_roles_cannot_reach_the_wakeup(db: PgConnection, role: str) -> None:
	with db.cursor() as cur:
		cur.execute(
			"SELECT has_schema_privilege(%s, 'generation_worker', 'USAGE'),"
			' has_function_privilege(%s, %s, %s)',
			(role, role, WAKEUP, 'EXECUTE'),
		)
		assert cur.fetchone() == (False, False)
		cur.execute(f'SET ROLE {role}')
		with pytest.raises(errors.InsufficientPrivilege):
			cur.execute(f'SELECT {WAKEUP}')
		cur.execute('RESET ROLE')


def test_downgrade_removes_the_wakeup_and_keeps_the_queue_and_generations(
	pdf_api: TestClient, db: PgConnection, session_factory: async_sessionmaker[AsyncSession]
) -> None:
	_accept(pdf_api)
	_accept(pdf_api)
	assert asyncio.run(
		_worker(session_factory, [FakeHandler(GenerationKind.BLOG)]).process_next_message()
	)
	kept = _generation_data(db)
	# Queued messages, documents, jobs, blog posts, translations.
	assert kept == (1, 2, 2, 1, 0)
	config = Config(str(ALEMBIC_INI_PATH))

	command.downgrade(config, REVISION_BEFORE_WAKEUP)

	assert _count(db, "SELECT count(*) FROM pg_namespace WHERE nspname = 'generation_worker'") == 0
	assert _generation_data(db) == kept

	command.upgrade(config, 'head')
	_register_worker_secrets(db)

	assert _request_run(db) is not None
	assert _generation_data(db) == kept


def test_applying_the_wakeup_again_keeps_one_definition(
	pdf_api: TestClient, db: PgConnection
) -> None:
	_accept(pdf_api)
	kept = _generation_data(db)
	config = Config(str(ALEMBIC_INI_PATH))

	# The revision runs once more over the objects it created.
	command.stamp(config, REVISION_BEFORE_WAKEUP)
	command.upgrade(config, 'head')

	assert (
		_count(
			db,
			"SELECT count(*) FROM pg_proc WHERE proname = 'request_run_if_messages_ready'"
			" AND pronamespace = 'generation_worker'::regnamespace",
		)
		== 1
	)
	assert _generation_data(db) == kept
	with db.cursor() as cur:
		cur.execute('SELECT has_function_privilege(%s, %s, %s)', ('anon', WAKEUP, 'EXECUTE'))
		assert cur.fetchone() == (False,)


def test_overlapping_wakeups_commit_the_generation_once(
	pdf_api: TestClient,
	db: PgConnection,
	session_factory: async_sessionmaker[AsyncSession],
	worker_service: WorkerServiceSetup,
) -> None:
	_, generation_id = _accept(pdf_api)
	first_handler = FakeHandler(GenerationKind.BLOG)
	first_handler.block = True
	second_handler = FakeHandler(GenerationKind.BLOG)
	worker_service.use_case = _worker(
		session_factory,
		[first_handler],
		visibility_timeout=timedelta(seconds=30),
		visibility_extension_interval=timedelta(seconds=10),
	)
	listener = socket.socket()
	listener.bind(('127.0.0.1', 0))
	_register_worker_secrets(db, base_url=f'http://127.0.0.1:{listener.getsockname()[1]}')

	async def scenario() -> tuple[httpx.Response, httpx.Response]:
		server = uvicorn.Server(uvicorn.Config(worker_app, log_level='warning'))
		serving = asyncio.create_task(server.serve(sockets=[listener]))
		while not server.started:
			await asyncio.sleep(0.05)
		async with httpx.AsyncClient(timeout=None) as client:

			async def deliver(request_id: int | None) -> httpx.Response:
				"""Send a wake-up's queued request as pg_net would."""
				with db.cursor() as cur:
					cur.execute(
						'SELECT url, headers FROM net.http_request_queue WHERE id = %s',
						(request_id,),
					)
					row = cur.fetchone()
				assert row is not None
				return await client.post(row[0], headers=row[1])

			first_run = asyncio.create_task(deliver(_request_run(db)))
			await first_handler.started.wait()
			# The next tick: the running attempt keeps its message hidden, so no run is requested.
			assert _request_run(db) is None
			# The attempt's hold lapses, as when its run is cut off, and a tick starts a second run
			# that takes the job over while the first is still generating.
			with db.cursor() as cur:
				cur.execute("SELECT pgmq.set_vt('generation', msg_id, 0) FROM pgmq.q_generation")
			worker_service.use_case = _worker(session_factory, [second_handler])
			second = await deliver(_request_run(db))
			first_handler.release.set()
			first = await first_run
		server.should_exit = True
		await serving
		return first, second

	first, second = asyncio.run(scenario())

	assert first.status_code == second.status_code == 200
	assert (first_handler.attempts, second_handler.attempts) == ([1], [2])
	assert _job(db, generation_id)[:3] == ('succeeded', 2, 100)
	assert _count(db, 'SELECT count(*) FROM blog_posts') == 1
	assert _count(db, "SELECT count(*) FROM blog_posts WHERE content LIKE '%attempt 2'") == 1
	assert _queue_length(db) == 0


# endregion
