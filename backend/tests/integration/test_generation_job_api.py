"""Accepting generation requests for uploaded PDFs and reading their state (#115)."""

import asyncio
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import psycopg2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as PgConnection
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from domain.entities import GenerationJob, UploadedPdf
from domain.repositories import GenerationState
from domain.value_objects import GenerationJobStatus, GenerationKind, UserId
from infrastructure.postgres.repositories import PostgresGenerationJobRepository
from tests import pdf_samples
from tests.integration.conftest import CurrentUser

QUEUE_NAME = 'generation'
FREE_MONTHLY_LIMIT = 10


@pytest.fixture
def db(database_url: str, pdf_api: TestClient) -> Iterator[PgConnection]:
	"""Direct connection to the API's database, to arrange rows and inspect the queue."""
	conn = psycopg2.connect(database_url)
	conn.autocommit = True
	yield conn
	conn.close()


@pytest.fixture
def pdf_id(pdf_api: TestClient) -> str:
	response = pdf_api.post(
		'/api/v1/pdfs', files={'file': ('paper.pdf', pdf_samples.text_pdf(), 'application/pdf')}
	)
	return response.json()['pdf_id']


def _request(
	client: TestClient, pdf_id: str, kind: str, retry_failed: bool = False
) -> httpx.Response:
	return client.post(
		f'/api/v1/pdfs/{pdf_id}/jobs', json={'kind': kind, 'retry_failed': retry_failed}
	)


def _queue_messages(db: PgConnection) -> list[dict[str, str]]:
	with db.cursor() as cur:
		cur.execute(f'SELECT message FROM pgmq.q_{QUEUE_NAME} ORDER BY msg_id')
		return [row[0] for row in cur.fetchall()]


def _job_count(db: PgConnection) -> int:
	with db.cursor() as cur:
		cur.execute('SELECT count(*) FROM generation_jobs')
		row = cur.fetchone()
	return row[0] if row is not None else 0


def _insert_finished_job(
	db: PgConnection, pdf_id: str, kind: str, status: str, requested_by: uuid.UUID
) -> uuid.UUID:
	job_id = uuid.uuid4()
	now = datetime.now(UTC)
	with db.cursor() as cur:
		cur.execute(
			'INSERT INTO generation_jobs'
			' (id, document_id, kind, requested_by, status, progress, started_at, finished_at,'
			' error_message)'
			' SELECT %s, id, %s, %s, %s, 100, %s, %s, %s FROM documents WHERE public_id = %s',
			(
				str(job_id),
				kind,
				str(requested_by),
				status,
				now,
				now,
				'生成に失敗しました' if status == 'failed' else None,
				pdf_id,
			),
		)
	return job_id


def _generation(body: dict, kind: str) -> dict:
	return next(item for item in body['generations'] if item['kind'] == kind)


# region S1: aggregation, other kinds, other owners and results


def test_concurrent_requests_share_one_generation(
	pdf_api: TestClient, db: PgConnection, pdf_id: str
) -> None:
	app = pdf_api.app
	assert isinstance(app, FastAPI)

	async def request_twice() -> list[httpx.Response]:
		transport = httpx.ASGITransport(app=app)
		async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
			return list(
				await asyncio.gather(
					*(
						client.post(f'/api/v1/pdfs/{pdf_id}/jobs', json={'kind': 'blog'})
						for _ in range(2)
					)
				)
			)

	first, second = asyncio.run(request_twice())

	assert (first.status_code, second.status_code) == (202, 202)
	generation_id = first.json()['generation_id']
	assert second.json()['generation_id'] == generation_id
	assert _queue_messages(db) == [
		{'pdf_id': pdf_id, 'kind': 'blog', 'generation_id': generation_id}
	]


def test_other_kind_gets_its_own_generation(
	pdf_api: TestClient, db: PgConnection, pdf_id: str
) -> None:
	blog = _request(pdf_api, pdf_id, 'blog').json()
	translation = _request(pdf_api, pdf_id, 'translation').json()

	assert blog['generation_id'] != translation['generation_id']
	assert [message['kind'] for message in _queue_messages(db)] == ['blog', 'translation']


def test_other_owner_cannot_request_or_see_generation(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str
) -> None:
	_request(pdf_api, pdf_id, 'blog')

	current_user.user_id = uuid.uuid4()

	assert _request(pdf_api, pdf_id, 'translation').status_code == 404
	assert pdf_api.get(f'/api/v1/pdfs/{pdf_id}').status_code == 404
	assert len(_queue_messages(db)) == 1


def test_completed_blog_returns_blog_post_id(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str
) -> None:
	assert current_user.user_id is not None
	job_id = _insert_finished_job(db, pdf_id, 'blog', 'succeeded', current_user.user_id)
	blog_post_id = uuid.uuid4()
	with db.cursor() as cur:
		cur.execute(
			'INSERT INTO blog_posts (id, document_id, language, content, job_id)'
			" SELECT %s, id, 'ja', '# 本文', %s FROM documents WHERE public_id = %s",
			(str(blog_post_id), str(job_id), pdf_id),
		)

	response = _request(pdf_api, pdf_id, 'blog')

	assert response.status_code == 200
	assert response.json()['generation_id'] == str(job_id)
	assert response.json()['blog_post_id'] == str(blog_post_id)
	detail = _generation(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json(), 'blog')
	assert (detail['status'], detail['blog_post_id']) == ('succeeded', str(blog_post_id))
	assert _queue_messages(db) == []


def test_completed_translation_returns_signed_url(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str
) -> None:
	assert current_user.user_id is not None
	path = f'/api/v1/pdfs/{pdf_id}/artifacts/layout_translation/download'
	assert pdf_api.get(path).status_code == 404
	job_id = _insert_finished_job(db, pdf_id, 'translation', 'succeeded', current_user.user_id)
	object_key = f'translations/{pdf_id}/ja.pdf'
	with db.cursor() as cur:
		cur.execute(
			'INSERT INTO translated_documents (document_id, language, object_key, job_id)'
			" SELECT id, 'ja', %s, %s FROM documents WHERE public_id = %s",
			(object_key, str(job_id), pdf_id),
		)

	detail = _generation(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json(), 'translation')

	assert detail['status'] == 'succeeded'
	translation_url = httpx.URL(detail['translation_url'])
	assert translation_url.path.endswith(object_key)
	assert 'response-content-disposition' not in translation_url.params
	assert translation_url.params['X-Amz-Expires'] == str(
		int(UploadedPdf.VIEW_URL_TTL.total_seconds())
	)
	download = pdf_api.get(path)
	assert download.status_code == 200
	download_url = httpx.URL(download.json()['url'])
	assert download_url.path.endswith(object_key)
	assert (
		download_url.params['response-content-disposition']
		== 'attachment; filename="translated.pdf"'
	)
	current_user.user_id = uuid.uuid4()
	assert pdf_api.get(path).status_code == 404


def test_list_includes_state_of_both_kinds(pdf_api: TestClient, pdf_id: str) -> None:
	generation_id = _request(pdf_api, pdf_id, 'blog').json()['generation_id']

	item = pdf_api.get('/api/v1/pdfs').json()['items'][0]

	assert _generation(item, 'blog')['generation_id'] == generation_id
	assert _generation(item, 'blog')['status'] == 'queued'
	assert _generation(item, 'translation')['status'] == 'not_requested'


# endregion

# region S2: queue failure, reload and retry


def test_queue_failure_leaves_no_request(
	pdf_api: TestClient, db: PgConnection, pdf_id: str
) -> None:
	with db.cursor() as cur:
		cur.execute('SELECT pgmq.drop_queue(%s)', (QUEUE_NAME,))

	response = _request(pdf_api, pdf_id, 'blog')

	assert response.status_code == 500
	assert _job_count(db) == 0
	assert _generation(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json(), 'blog')['status'] == (
		'not_requested'
	)


def test_state_is_kept_after_reload(pdf_api: TestClient, pdf_id: str) -> None:
	accepted = _request(pdf_api, pdf_id, 'blog').json()

	# A new page load only has the PDF ID: the state comes back from the server.
	detail = _generation(pdf_api.get(f'/api/v1/pdfs/{pdf_id}').json(), 'blog')

	assert detail['generation_id'] == accepted['generation_id']
	assert (detail['status'], detail['progress']) == ('queued', 0)


def test_failed_job_is_returned_without_retry(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str
) -> None:
	assert current_user.user_id is not None
	failed_id = _insert_finished_job(db, pdf_id, 'blog', 'failed', current_user.user_id)

	response = _request(pdf_api, pdf_id, 'blog')

	assert response.status_code == 200
	body = response.json()
	assert (body['generation_id'], body['status']) == (str(failed_id), 'failed')
	assert body['error_message'] == '生成に失敗しました'
	assert _job_count(db) == 1
	assert _queue_messages(db) == []


def test_explicit_retry_issues_new_generation(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str
) -> None:
	assert current_user.user_id is not None
	failed_id = _insert_finished_job(db, pdf_id, 'blog', 'failed', current_user.user_id)

	response = _request(pdf_api, pdf_id, 'blog', retry_failed=True)

	assert response.status_code == 202
	generation_id = response.json()['generation_id']
	assert generation_id != str(failed_id)
	assert _job_count(db) == 2
	assert [message['generation_id'] for message in _queue_messages(db)] == [generation_id]


def test_retry_flag_is_ignored_while_running(
	pdf_api: TestClient, db: PgConnection, pdf_id: str
) -> None:
	generation_id = _request(pdf_api, pdf_id, 'blog').json()['generation_id']

	response = _request(pdf_api, pdf_id, 'blog', retry_failed=True)

	assert (response.status_code, response.json()['generation_id']) == (202, generation_id)
	assert _job_count(db) == 1


# endregion

# region S3: disabled kinds and the monthly limit


@pytest.mark.parametrize('kind', ['blog', 'translation'])
def test_disabled_kind_is_503_and_creates_nothing(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str, kind: str
) -> None:
	current_user.enabled_kinds = frozenset()

	assert _request(pdf_api, pdf_id, kind).status_code == 503
	assert _job_count(db) == 0
	assert _queue_messages(db) == []


@pytest.mark.parametrize('kind', ['blog', 'translation'])
def test_monthly_limit_counts_both_kinds(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str, kind: str
) -> None:
	assert current_user.user_id is not None
	for index in range(FREE_MONTHLY_LIMIT):
		# Use the other kind for the target document so a cached success cannot
		# bypass the quota check.
		counted_kind = (
			('translation' if kind == 'blog' else 'blog')
			if index == 0
			else ('blog' if index % 2 else 'translation')
		)
		counted_pdf_id = pdf_id
		if counted_kind == kind:
			registered = pdf_api.post(
				'/api/v1/pdfs',
				files={'file': ('example.pdf', pdf_samples.text_pdf(), 'application/pdf')},
			)
			counted_pdf_id = registered.json()['pdf_id']
		_insert_finished_job(db, counted_pdf_id, counted_kind, 'succeeded', current_user.user_id)

	response = _request(pdf_api, pdf_id, kind, retry_failed=True)

	assert response.status_code == 429
	assert response.json()['detail'] == {'reason': 'limit_exceeded', 'monthly': FREE_MONTHLY_LIMIT}
	assert _job_count(db) == FREE_MONTHLY_LIMIT
	assert _queue_messages(db) == []


@pytest.mark.parametrize('kind', ['blog', 'translation'])
def test_failed_generation_releases_monthly_quota(
	pdf_api: TestClient, db: PgConnection, current_user: CurrentUser, pdf_id: str, kind: str
) -> None:
	assert current_user.user_id is not None
	other_kind = 'translation' if kind == 'blog' else 'blog'
	for _ in range(FREE_MONTHLY_LIMIT - 1):
		_insert_finished_job(db, pdf_id, other_kind, 'succeeded', current_user.user_id)
	failed_id = _insert_finished_job(db, pdf_id, kind, 'failed', current_user.user_id)

	response = _request(pdf_api, pdf_id, kind, retry_failed=True)

	assert response.status_code == 202
	assert response.json()['generation_id'] != str(failed_id)
	assert len(_queue_messages(db)) == 1


def test_unknown_kind_is_rejected(pdf_api: TestClient, pdf_id: str) -> None:
	assert _request(pdf_api, pdf_id, 'summary').status_code == 422


# endregion


def test_queue_message_has_only_ids(pdf_api: TestClient, db: PgConnection, pdf_id: str) -> None:
	generation_id = _request(pdf_api, pdf_id, 'translation').json()['generation_id']

	assert json.dumps(_queue_messages(db), sort_keys=True) == json.dumps(
		[{'generation_id': generation_id, 'kind': 'translation', 'pdf_id': pdf_id}], sort_keys=True
	)


def test_second_transaction_waits_and_gets_the_first_job(
	database_url: str, current_user: CurrentUser, pdf_api: TestClient, pdf_id: str
) -> None:
	"""Force the overlap: the second insert starts while the first is still uncommitted."""
	assert current_user.user_id is not None
	requested_by = UserId(current_user.user_id)
	session_factory = async_sessionmaker(
		create_async_engine(
			database_url.replace('postgresql://', 'postgresql+asyncpg://', 1), poolclass=NullPool
		),
		expire_on_commit=False,
	)

	async def race() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
		async with session_factory() as first, session_factory() as second:
			document_id = (
				await first.execute(
					text('SELECT id FROM documents WHERE public_id = :pdf_id'), {'pdf_id': pdf_id}
				)
			).scalar_one()
			first_job = GenerationJob.request(document_id, GenerationKind.BLOG, requested_by)
			second_job = GenerationJob.request(document_id, GenerationKind.BLOG, requested_by)
			await PostgresGenerationJobRepository(first).add_unless_active(first_job)
			# Blocks on uq_generation_jobs_active until the first transaction commits.
			pending = asyncio.create_task(
				PostgresGenerationJobRepository(second).add_unless_active(second_job)
			)
			await asyncio.sleep(0.5)
			assert not pending.done()
			await first.commit()
			winner = (await pending).job
			await second.commit()
			return first_job.id, second_job.id, winner.id

	first_id, second_id, winner_id = asyncio.run(race())

	assert winner_id == first_id != second_id


def test_conflicting_job_that_finishes_before_the_reread_is_returned(
	database_url: str, current_user: CurrentUser, pdf_api: TestClient, pdf_id: str
) -> None:
	"""The blocking job finishes between the conflicting insert and the follow-up read."""
	assert current_user.user_id is not None
	requested_by = UserId(current_user.user_id)
	engine = create_async_engine(
		database_url.replace('postgresql://', 'postgresql+asyncpg://', 1), poolclass=NullPool
	)
	session_factory = async_sessionmaker(engine, expire_on_commit=False)
	finisher = psycopg2.connect(database_url)
	finisher.autocommit = True
	first_job_id: list[uuid.UUID] = []

	def finish_first_job_before_reread(
		conn: object, cursor: object, statement: str, *args: object
	) -> None:
		# Only the read after a conflict selects jobs joined with their outputs.
		if not first_job_id or 'LEFT OUTER JOIN blog_posts' not in statement:
			return
		with finisher.cursor() as cur:
			cur.execute(
				"UPDATE generation_jobs SET status = 'succeeded', progress = 100,"
				' started_at = now(), finished_at = now() WHERE id = %s',
				(str(first_job_id[0]),),
			)
		first_job_id.clear()

	async def race() -> GenerationState:
		async with session_factory() as first:
			document_id = (
				await first.execute(
					text('SELECT id FROM documents WHERE public_id = :pdf_id'), {'pdf_id': pdf_id}
				)
			).scalar_one()
			first_job = GenerationJob.request(document_id, GenerationKind.BLOG, requested_by)
			await PostgresGenerationJobRepository(first).add_unless_active(first_job)
			await first.commit()
		first_job_id.append(first_job.id)
		event.listen(engine.sync_engine, 'before_cursor_execute', finish_first_job_before_reread)
		async with session_factory() as second:
			second_job = GenerationJob.request(document_id, GenerationKind.BLOG, requested_by)
			state = await PostgresGenerationJobRepository(second).add_unless_active(second_job)
			await second.commit()
		return state

	state = asyncio.run(race())
	finisher.close()

	assert state.job.status == GenerationJobStatus.SUCCEEDED
	assert not first_job_id, 'the job was not finished between the insert and the reread'
