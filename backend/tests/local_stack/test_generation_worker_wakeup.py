"""pg_cron waking the Docker Compose worker over pg_net (#136), on the developer's running stack.

pg_cron runs jobs, and pg_net sends requests, only from the database named by
``cron.database_name`` / ``pg_net.database_name`` (``postgres``). Unlike tests/integration, these
tests therefore use the local ``postgres`` database itself and the ``worker`` service of
docker-compose.yml: run ``supabase start`` and ``docker compose up`` first, then
``uv run pytest -m local_stack``. They migrate that database to head, register the local Vault
secrets (scripts/register_local_worker_secrets.sql) and leave the queue and data as they found
them. pg_cron ticks once a minute, so a test may wait up to about a minute and a half.
"""

import json
import subprocess
import time
import uuid
from collections.abc import Iterator
from datetime import datetime

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2.extensions import connection as PgConnection

from domain.value_objects import PdfPaperId
from tests.integration.conftest import ALEMBIC_INI_PATH, LOCAL_SUPABASE_ADMIN_URL

pytestmark = pytest.mark.local_stack

BACKEND_ROOT = ALEMBIC_INI_PATH.parent
REVISION_BEFORE_WAKEUP = 'd1de354bc9e5'
CRON_JOB_NAME = 'request-generation-worker-run'
WAKEUP = 'generation_worker.request_run_if_messages_ready()'
RUN_PATH = '/api/v1/internal/generation-worker/runs'
# docker-compose.yml's local-only worker token, which the script below puts in Vault.
LOCAL_WORKER_TOKEN = 'local-generation-worker-token'
REGISTER_SECRETS_SQL = BACKEND_ROOT / 'scripts' / 'register_local_worker_secrets.sql'
DB_CONTAINER = 'supabase_db_jaxiv'
WORKER_CONTAINER = 'jaxiv-worker'
# One full pg_cron period, plus the time the run and pg_net take to answer.
TICK_WAIT_SECONDS = 90
# Longer than pg_net's default request timeout (5 s).
LONG_RUN_SECONDS = 8
DRAINED_ONE = {'processed_messages': 1, 'stop_reason': 'queue_empty'}


def _fetch(db: PgConnection, sql: str, params: tuple = ()) -> list[tuple]:
	with db.cursor() as cur:
		cur.execute(sql, params)
		return cur.fetchall()


def _scalar(db: PgConnection, sql: str, params: tuple = ()) -> object:
	return _fetch(db, sql, params)[0][0]


def _cron_jobs(db: PgConnection) -> list[tuple]:
	return _fetch(
		db,
		'SELECT schedule, command, database, username, active FROM cron.job WHERE jobname = %s',
		(CRON_JOB_NAME,),
	)


def _generation_data(db: PgConnection) -> tuple[object, ...]:
	return tuple(
		_scalar(db, f'SELECT count(*) FROM {table}')
		for table in (
			'pgmq.q_generation',
			'documents',
			'generation_jobs',
			'blog_posts',
			'translated_documents',
		)
	)


def _last_response_id(db: PgConnection) -> int:
	last = _scalar(db, 'SELECT coalesce(max(id), 0) FROM net._http_response')
	assert isinstance(last, int)
	return last


def _responses_after(db: PgConnection, last_id: int) -> list[tuple]:
	return _fetch(
		db,
		'SELECT status_code, timed_out, content FROM net._http_response WHERE id > %s ORDER BY id',
		(last_id,),
	)


def _wait_for_response(db: PgConnection, request_id: object) -> tuple:
	deadline = time.monotonic() + TICK_WAIT_SECONDS
	while time.monotonic() < deadline:
		rows = _fetch(
			db,
			'SELECT status_code, timed_out, content FROM net._http_response WHERE id = %s',
			(request_id,),
		)
		if rows:
			return rows[0]
		time.sleep(0.5)
	pytest.fail(f'pg_net recorded no response to request {request_id}')


def _send_message(db: PgConnection, generation_id: uuid.UUID) -> int:
	message = {
		'pdf_id': str(PdfPaperId.generate()),
		'kind': 'blog',
		'generation_id': str(generation_id),
	}
	msg_id = _scalar(db, "SELECT pgmq.send('generation', %s::jsonb)", (json.dumps(message),))
	assert isinstance(msg_id, int)
	return msg_id


@pytest.fixture(scope='module')
def started_at() -> datetime:
	return datetime.now().astimezone()


@pytest.fixture(scope='module')
def stack_db(started_at: datetime) -> Iterator[PgConnection]:
	with pytest.MonkeyPatch.context() as env:
		env.setenv('POSTGRES_URL', LOCAL_SUPABASE_ADMIN_URL)
		command.upgrade(Config(str(ALEMBIC_INI_PATH)), 'head')
	db = psycopg2.connect(LOCAL_SUPABASE_ADMIN_URL)
	db.autocommit = True
	with db.cursor() as cur:
		cur.execute(REGISTER_SECRETS_SQL.read_text())
	assert _scalar(db, 'SELECT count(*) FROM pgmq.q_generation') == 0, (
		'Empty the local generation queue before running these tests.'
	)
	yield db
	db.close()


@pytest.fixture
def cron_paused(stack_db: PgConnection) -> Iterator[None]:
	"""Keep pg_cron from starting runs while a test calls the worker itself."""
	_fetch(
		stack_db,
		'SELECT cron.alter_job(jobid, active := false) FROM cron.job WHERE jobname = %s',
		(CRON_JOB_NAME,),
	)
	yield
	_fetch(
		stack_db,
		'SELECT cron.alter_job(jobid, active := true) FROM cron.job WHERE jobname = %s',
		(CRON_JOB_NAME,),
	)


class HeldGeneration:
	"""A queued generation whose job row a test keeps locked, so a run taking it waits.

	Releasing deletes the job: the waiting run then finds no job, drops the message and ends,
	so the worker never reaches a real handler.
	"""

	def __init__(self, db: PgConnection) -> None:
		self.document_id = uuid.uuid4()
		self.generation_id = uuid.uuid4()
		with db.cursor() as cur:
			cur.execute(
				'INSERT INTO documents (id, public_id, source_type, visibility)'
				" VALUES (%s, %s, 'arxiv', 'public')",
				(str(self.document_id), f'local-stack-{self.document_id.hex}'),
			)
			cur.execute(
				'INSERT INTO generation_jobs (id, document_id, kind, requested_by)'
				" VALUES (%s, %s, 'blog', %s)",
				(str(self.generation_id), str(self.document_id), str(uuid.uuid4())),
			)
		self.msg_id = _send_message(db, self.generation_id)
		self._lock = psycopg2.connect(LOCAL_SUPABASE_ADMIN_URL)
		with self._lock.cursor() as cur:
			cur.execute(
				'SELECT id FROM generation_jobs WHERE id = %s FOR UPDATE',
				(str(self.generation_id),),
			)

	def release(self) -> None:
		if self._lock.closed:
			return
		with self._lock.cursor() as cur:
			cur.execute('DELETE FROM generation_jobs WHERE id = %s', (str(self.generation_id),))
			cur.execute('DELETE FROM documents WHERE id = %s', (str(self.document_id),))
		self._lock.commit()
		self._lock.close()


@pytest.fixture
def held_generation(stack_db: PgConnection) -> Iterator[HeldGeneration]:
	held = HeldGeneration(stack_db)
	yield held
	held.release()
	_fetch(stack_db, "SELECT pgmq.delete('generation', %s)", (held.msg_id,))


# region S2: one cron job, kept through re-application and downgrade


def test_one_cron_job_requests_runs_every_minute(stack_db: PgConnection) -> None:
	assert _cron_jobs(stack_db) == [('* * * * *', f'SELECT {WAKEUP}', 'postgres', 'postgres', True)]


def test_reapplying_and_downgrading_keep_one_job_and_the_data(
	stack_db: PgConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setenv('POSTGRES_URL', LOCAL_SUPABASE_ADMIN_URL)
	config = Config(str(ALEMBIC_INI_PATH))
	job = [('* * * * *', f'SELECT {WAKEUP}', 'postgres', 'postgres', True)]
	kept = _generation_data(stack_db)

	# The revision runs once more over the objects it created.
	command.stamp(config, REVISION_BEFORE_WAKEUP)
	command.upgrade(config, 'head')
	assert _cron_jobs(stack_db) == job

	command.downgrade(config, REVISION_BEFORE_WAKEUP)
	assert _cron_jobs(stack_db) == []
	assert _scalar(stack_db, "SELECT to_regnamespace('generation_worker')") is None
	assert _generation_data(stack_db) == kept

	command.upgrade(config, 'head')
	assert _cron_jobs(stack_db) == job
	assert _generation_data(stack_db) == kept


# endregion

# region S1: the 1-minute tick calls the Compose worker only while messages are ready


def test_tick_on_an_empty_queue_calls_no_worker(stack_db: PgConnection) -> None:
	since = _scalar(stack_db, 'SELECT now()')
	last_response = _last_response_id(stack_db)

	deadline = time.monotonic() + TICK_WAIT_SECONDS
	ticks: list[tuple] = []
	while not ticks and time.monotonic() < deadline:
		time.sleep(1)
		ticks = _fetch(
			stack_db,
			'SELECT status, return_message FROM cron.job_run_details'
			' JOIN cron.job USING (jobid)'
			" WHERE jobname = %s AND start_time > %s AND status IN ('succeeded', 'failed')",
			(CRON_JOB_NAME, since),
		)
	assert ticks == [('succeeded', '1 row')]
	# A request, had the tick made one, would be answered within a few seconds.
	time.sleep(5)
	assert _responses_after(stack_db, last_response) == []


def test_tick_with_a_ready_message_calls_the_compose_worker_with_the_token(
	stack_db: PgConnection,
) -> None:
	last_response = _last_response_id(stack_db)
	# A generation without a job: the worker drops its message, so no real handler runs.
	msg_id = _send_message(stack_db, uuid.uuid4())

	deadline = time.monotonic() + TICK_WAIT_SECONDS
	responses: list[tuple] = []
	while not responses and time.monotonic() < deadline:
		time.sleep(1)
		responses = _responses_after(stack_db, last_response)

	# The worker answers 401 without the shared token; 200 means it ran with it.
	assert [
		(status, timed_out, json.loads(content)) for status, timed_out, content in responses
	] == [(200, False, DRAINED_ONE)]
	assert (
		_fetch(stack_db, 'SELECT msg_id FROM pgmq.q_generation WHERE msg_id = %s', (msg_id,)) == []
	)


# endregion

# region pg_net and runs longer than its wait


def test_wakeup_keeps_waiting_while_the_run_outlasts_pg_net_default_timeout(
	stack_db: PgConnection, cron_paused: None, held_generation: HeldGeneration
) -> None:
	started = time.monotonic()
	request_id = _scalar(stack_db, f'SELECT {WAKEUP}')
	time.sleep(LONG_RUN_SECONDS)
	held_generation.release()

	status, timed_out, content = _wait_for_response(stack_db, request_id)

	assert (status, timed_out, json.loads(content)) == (200, False, DRAINED_ONE)
	assert time.monotonic() - started >= LONG_RUN_SECONDS


def test_run_goes_on_after_pg_net_stops_waiting(
	stack_db: PgConnection, cron_paused: None, held_generation: HeldGeneration
) -> None:
	# The wake-up's own request, sent with a 2-second wait instead of the run's whole length.
	request_id = _scalar(
		stack_db,
		'SELECT net.http_post('
		"url := (SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'generation_worker_base_url') || %s,"
		" headers := jsonb_build_object('Authorization', 'Bearer ' || (SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'generation_worker_token')),"
		' timeout_milliseconds := 2000)',
		(RUN_PATH,),
	)
	status, timed_out, _ = _wait_for_response(stack_db, request_id)
	assert (status, timed_out) == (None, True)

	held_generation.release()

	deadline = time.monotonic() + 10
	remaining: list[tuple] = [(held_generation.msg_id,)]
	while remaining and time.monotonic() < deadline:
		time.sleep(0.5)
		remaining = _fetch(
			stack_db,
			'SELECT msg_id FROM pgmq.q_generation WHERE msg_id = %s',
			(held_generation.msg_id,),
		)
	assert remaining == []


# endregion

# region S2: the token stays out of SQL and logs


def test_the_token_stays_out_of_definitions_and_logs(
	stack_db: PgConnection, started_at: datetime
) -> None:
	definition = _scalar(stack_db, f"SELECT pg_get_functiondef('{WAKEUP}'::regprocedure)")
	assert isinstance(definition, str)
	assert 'vault.decrypted_secrets' in definition
	assert LOCAL_WORKER_TOKEN not in definition
	migration = next(
		(BACKEND_ROOT / 'alembic' / 'versions').glob('*_add_generation_worker_wakeup_*.py')
	)
	assert LOCAL_WORKER_TOKEN not in migration.read_text()
	# The ticks of this module's tests, and none of them logged the token.
	ticks_since_start = (
		'SELECT count(*) FROM cron.job_run_details run JOIN cron.job job USING (jobid)'
		' WHERE job.jobname = %s AND run.start_time > %s'
	)
	assert _scalar(stack_db, ticks_since_start, (CRON_JOB_NAME, started_at)) != 0
	assert (
		_scalar(
			stack_db,
			f'{ticks_since_start} AND (run.command LIKE %s OR run.return_message LIKE %s)',
			(CRON_JOB_NAME, started_at, f'%{LOCAL_WORKER_TOKEN}%', f'%{LOCAL_WORKER_TOKEN}%'),
		)
		== 0
	)
	container_logs = {}
	for container in (DB_CONTAINER, WORKER_CONTAINER):
		result = subprocess.run(
			['docker', 'logs', '--since', started_at.isoformat(), container],
			capture_output=True,
			text=True,
			check=True,
		)
		container_logs[container] = result.stdout + result.stderr
	assert f'"POST {RUN_PATH} HTTP/1.1" 200' in container_logs[WORKER_CONTAINER]
	assert all(LOCAL_WORKER_TOKEN not in logs for logs in container_logs.values())


# endregion
