"""Persistence contract for documents, generation jobs, their outputs and the PGMQ queue (#113)."""

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import psycopg2
import pytest
from psycopg2 import errors
from psycopg2.extensions import connection as PgConnection

from domain.value_objects import PdfPaperId

REVISION_BEFORE_GENERATION = '78cc8be73d74'
QUEUE_NAME = 'generation'
CLIENT_ROLES = ['anon', 'authenticated']
NEW_TABLES = ['documents', 'generation_jobs', 'blog_posts', 'translated_documents']
ARXIV_PUBLIC_ID = '2401.12345'


def _insert_arxiv_document(conn: PgConnection, public_id: str = ARXIV_PUBLIC_ID) -> uuid.UUID:
	document_id = uuid.uuid4()
	with conn.cursor() as cur:
		cur.execute(
			"INSERT INTO documents (id, public_id, source_type, visibility) VALUES (%s, %s, 'arxiv', 'public')",
			(str(document_id), public_id),
		)
	return document_id


def _insert_upload_document(conn: PgConnection, owner_id: uuid.UUID) -> uuid.UUID:
	document_id = uuid.uuid4()
	public_id = str(PdfPaperId.generate())
	with conn.cursor() as cur:
		cur.execute(
			'INSERT INTO documents (id, public_id, source_type, owner_id, object_key, file_name, byte_size)'
			" VALUES (%s, %s, 'upload', %s, %s, 'paper.pdf', 1024)",
			(str(document_id), public_id, str(owner_id), f'uploads/{owner_id}/{public_id}.pdf'),
		)
	return document_id


def _insert_job(
	conn: PgConnection,
	document_id: uuid.UUID,
	kind: str = 'blog',
	status: str = 'queued',
	language: str = 'ja',
) -> uuid.UUID:
	job_id = uuid.uuid4()
	started_at = None if status == 'queued' else datetime.now(UTC)
	finished_at = datetime.now(UTC) if status in ('succeeded', 'failed') else None
	error_message = 'boom' if status == 'failed' else None
	with conn.cursor() as cur:
		cur.execute(
			'INSERT INTO generation_jobs'
			' (id, document_id, kind, language, requested_by, status, started_at, finished_at, error_message)'
			' VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
			(
				str(job_id),
				str(document_id),
				kind,
				language,
				str(uuid.uuid4()),
				status,
				started_at,
				finished_at,
				error_message,
			),
		)
	return job_id


def _insert_blog_post(conn: PgConnection, document_id: uuid.UUID, job_id: uuid.UUID) -> None:
	with conn.cursor() as cur:
		cur.execute(
			"INSERT INTO blog_posts (id, document_id, language, content, job_id) VALUES (%s, %s, 'ja', '# body', %s)",
			(str(uuid.uuid4()), str(document_id), str(job_id)),
		)


def _insert_translated_document(
	conn: PgConnection, document_id: uuid.UUID, job_id: uuid.UUID, object_key: str
) -> None:
	with conn.cursor() as cur:
		cur.execute(
			"INSERT INTO translated_documents (document_id, language, object_key, job_id) VALUES (%s, 'ja', %s, %s)",
			(str(document_id), object_key, str(job_id)),
		)


def _count(conn: PgConnection, table: str) -> int:
	with conn.cursor() as cur:
		cur.execute(f'SELECT count(*) FROM {table}')
		row = cur.fetchone()
	return row[0] if row is not None else 0


# region S1: migrations and queue


def test_empty_database_upgrades_to_head_with_tables_and_queue(head_db: PgConnection) -> None:
	with head_db.cursor() as cur:
		cur.execute(
			'SELECT ' + ', '.join(f"to_regclass('public.{table}')::text" for table in NEW_TABLES)
		)
		assert cur.fetchone() == tuple(NEW_TABLES)
		cur.execute('SELECT queue_name FROM pgmq.list_queues()')
		assert (QUEUE_NAME,) in cur.fetchall()


def test_upgrade_keeps_existing_tables_and_rows(
	database_url: str, upgrade: Callable[[str], None]
) -> None:
	upgrade(REVISION_BEFORE_GENERATION)
	now = datetime.now(UTC)
	user_id = str(uuid.uuid4())
	blog_id = str(uuid.uuid4())
	conn = psycopg2.connect(database_url)
	with conn, conn.cursor() as cur:
		cur.execute(
			'INSERT INTO blogpostcontentmodel'
			' (id, paper_id, title, summary, authors, content, source_type, created_at, updated_at)'
			" VALUES (%s, %s, 'Existing', '', '{}', 'body', 'arxiv', %s, %s)",
			(blog_id, ARXIV_PUBLIC_ID, now, now),
		)
		cur.execute(
			'INSERT INTO arxivpapermetadatawithtranslatedurlmodel'
			' (id, paper_id, title, summary, published_date, authors, source_url,'
			' translated_file_storage_path, translated_url)'
			" VALUES (%s, %s, 'Existing', '', %s, '{}', 'src', 'path', 'url')",
			(str(uuid.uuid4()), ARXIV_PUBLIC_ID, now),
		)
		cur.execute(
			'INSERT INTO chat_thread (id, paper_id, user_id, messages, created_at, updated_at)'
			" VALUES (%s, %s, %s, '[]', %s, %s)",
			(str(uuid.uuid4()), ARXIV_PUBLIC_ID, user_id, now, now),
		)
		cur.execute(
			'INSERT INTO digest_delivery_log (id, user_id, blog_post_id, sent_at) VALUES (%s, %s, %s, %s)',
			(str(uuid.uuid4()), user_id, blog_id, now),
		)
	conn.close()

	upgrade('head')

	conn = psycopg2.connect(database_url)
	with conn.cursor() as cur:
		cur.execute('SELECT title, content FROM blogpostcontentmodel')
		assert cur.fetchall() == [('Existing', 'body')]
	for table in ('arxivpapermetadatawithtranslatedurlmodel', 'chat_thread', 'digest_delivery_log'):
		assert _count(conn, table) == 1
	for table in NEW_TABLES:
		assert _count(conn, table) == 0
	conn.close()


def test_server_can_send_and_read_queue_message(head_db: PgConnection) -> None:
	message = {'job_id': str(uuid.uuid4())}
	with head_db, head_db.cursor() as cur:
		cur.execute('SELECT pgmq.send(%s, %s::jsonb)', (QUEUE_NAME, json.dumps(message)))
		cur.execute('SELECT message FROM pgmq.read(%s, 30, 1)', (QUEUE_NAME,))
		assert cur.fetchall() == [(message,)]


# endregion

# region S2: constraints


def test_valid_arxiv_and_upload_documents_are_accepted(head_db: PgConnection) -> None:
	with head_db:
		_insert_arxiv_document(head_db)
		_insert_upload_document(head_db, uuid.uuid4())
	with head_db.cursor() as cur:
		cur.execute('SELECT source_type, visibility FROM documents ORDER BY source_type')
		assert cur.fetchall() == [('arxiv', 'public'), ('upload', 'private')]


@pytest.mark.parametrize(
	('columns', 'values'),
	[
		pytest.param(
			'public_id, source_type, visibility, owner_id',
			f"'{ARXIV_PUBLIC_ID}', 'arxiv', 'public', gen_random_uuid()",
			id='arxiv-with-owner',
		),
		pytest.param(
			'public_id, source_type, visibility',
			f"'{ARXIV_PUBLIC_ID}', 'arxiv', 'private'",
			id='arxiv-not-public',
		),
		pytest.param(
			'public_id, source_type, visibility, object_key, file_name, byte_size',
			f"'{ARXIV_PUBLIC_ID}', 'arxiv', 'public', 'k', 'a.pdf', 1",
			id='arxiv-with-file',
		),
		pytest.param(
			'public_id, source_type, visibility',
			"'pdf-00000000000000000000000000000000', 'arxiv', 'public'",
			id='arxiv-with-pdf-id',
		),
		pytest.param(
			'public_id, source_type, object_key, file_name, byte_size',
			"'pdf-00000000000000000000000000000000', 'upload', 'k', 'a.pdf', 1",
			id='upload-without-owner',
		),
		pytest.param(
			'public_id, source_type, owner_id, file_name, byte_size',
			"'pdf-00000000000000000000000000000000', 'upload', gen_random_uuid(), 'a.pdf', 1",
			id='upload-without-object-key',
		),
		pytest.param(
			'public_id, source_type, owner_id, object_key, file_name, byte_size',
			"'pdf-00000000000000000000000000000000', 'upload', gen_random_uuid(), 'k', 'a.pdf', 0",
			id='upload-empty-file',
		),
		pytest.param(
			'public_id, source_type, owner_id, object_key, file_name, byte_size',
			f"'{ARXIV_PUBLIC_ID}', 'upload', gen_random_uuid(), 'k', 'a.pdf', 1",
			id='upload-with-arxiv-id',
		),
		pytest.param(
			'public_id, source_type, owner_id, object_key, file_name, byte_size, visibility',
			"'pdf-00000000000000000000000000000000', 'upload', gen_random_uuid(), 'k', 'a.pdf', 1, 'everyone'",
			id='unknown-visibility',
		),
		pytest.param(
			'public_id, source_type, visibility',
			f"'{ARXIV_PUBLIC_ID}', 'web', 'public'",
			id='unknown-source-type',
		),
	],
)
def test_invalid_document_is_rejected(head_db: PgConnection, columns: str, values: str) -> None:
	with pytest.raises(errors.CheckViolation), head_db, head_db.cursor() as cur:
		cur.execute(f'INSERT INTO documents (id, {columns}) VALUES (gen_random_uuid(), {values})')


def test_duplicate_public_id_is_rejected(head_db: PgConnection) -> None:
	with head_db:
		_insert_arxiv_document(head_db)
	with pytest.raises(errors.UniqueViolation), head_db:
		_insert_arxiv_document(head_db)


@pytest.mark.parametrize('first_status', ['queued', 'running'])
@pytest.mark.parametrize('second_status', ['queued', 'running'])
def test_second_active_job_for_same_document_kind_language_is_rejected(
	head_db: PgConnection, first_status: str, second_status: str
) -> None:
	with head_db:
		document_id = _insert_arxiv_document(head_db)
		_insert_job(head_db, document_id, status=first_status)
	with pytest.raises(errors.UniqueViolation), head_db:
		_insert_job(head_db, document_id, status=second_status)


def test_other_kind_language_and_finished_history_are_kept(head_db: PgConnection) -> None:
	with head_db:
		document_id = _insert_arxiv_document(head_db)
		_insert_job(head_db, document_id, kind='blog', status='failed')
		_insert_job(head_db, document_id, kind='blog', status='succeeded')
		_insert_job(head_db, document_id, kind='blog', status='queued')
		_insert_job(head_db, document_id, kind='translation', status='running')
		_insert_job(head_db, document_id, kind='blog', status='queued', language='en')
	assert _count(head_db, 'generation_jobs') == 5


@pytest.mark.parametrize(
	'overrides',
	[
		pytest.param({'started_at': 'now()'}, id='queued-started'),
		pytest.param({'status': "'running'"}, id='running-not-started'),
		pytest.param(
			{'status': "'running'", 'started_at': 'now()', 'finished_at': 'now()'},
			id='running-finished',
		),
		pytest.param({'status': "'succeeded'", 'started_at': 'now()'}, id='succeeded-not-finished'),
		pytest.param(
			{'status': "'failed'", 'started_at': 'now()', 'finished_at': 'now()'},
			id='failed-without-error',
		),
		pytest.param({'status': "'cancelled'"}, id='unknown-status'),
		pytest.param({'progress': '101'}, id='progress-over-100'),
		pytest.param({'attempt': '-1'}, id='negative-attempt'),
		pytest.param({'kind': "'summary'"}, id='unknown-kind'),
		pytest.param({'language': "''"}, id='empty-language'),
	],
)
def test_invalid_job_state_is_rejected(head_db: PgConnection, overrides: dict[str, str]) -> None:
	# Defaults describe a valid queued job; each case breaks one rule.
	columns = {'kind': "'blog'", 'status': "'queued'", **overrides}
	with head_db:
		document_id = _insert_arxiv_document(head_db)
	with pytest.raises(errors.CheckViolation), head_db, head_db.cursor() as cur:
		cur.execute(
			f'INSERT INTO generation_jobs (id, document_id, requested_by, {", ".join(columns)})'
			f' VALUES (gen_random_uuid(), %s, gen_random_uuid(), {", ".join(columns.values())})',
			(str(document_id),),
		)


def test_job_for_unknown_document_is_rejected(head_db: PgConnection) -> None:
	with pytest.raises(errors.ForeignKeyViolation), head_db:
		_insert_job(head_db, uuid.uuid4())


def test_second_blog_post_for_same_document_language_is_rejected(head_db: PgConnection) -> None:
	with head_db:
		document_id = _insert_arxiv_document(head_db)
		job_id = _insert_job(head_db, document_id, status='succeeded')
		_insert_blog_post(head_db, document_id, job_id)
	with pytest.raises(errors.UniqueViolation), head_db:
		_insert_blog_post(head_db, document_id, job_id)


def test_second_translation_for_same_document_language_is_rejected(head_db: PgConnection) -> None:
	with head_db:
		document_id = _insert_arxiv_document(head_db)
		job_id = _insert_job(head_db, document_id, kind='translation', status='succeeded')
		_insert_translated_document(head_db, document_id, job_id, 'translations/a.pdf')
	with pytest.raises(errors.UniqueViolation), head_db:
		_insert_translated_document(head_db, document_id, job_id, 'translations/b.pdf')


def test_translation_object_key_is_unique(head_db: PgConnection) -> None:
	with head_db:
		first = _insert_arxiv_document(head_db)
		second = _insert_arxiv_document(head_db, public_id='2401.54321')
		first_job = _insert_job(head_db, first, kind='translation', status='succeeded')
		second_job = _insert_job(head_db, second, kind='translation', status='succeeded')
		_insert_translated_document(head_db, first, first_job, 'translations/a.pdf')
	with pytest.raises(errors.UniqueViolation), head_db:
		_insert_translated_document(head_db, second, second_job, 'translations/a.pdf')


def test_output_for_unknown_job_is_rejected(head_db: PgConnection) -> None:
	with head_db:
		document_id = _insert_arxiv_document(head_db)
	with pytest.raises(errors.ForeignKeyViolation), head_db:
		_insert_blog_post(head_db, document_id, uuid.uuid4())


def test_deleting_document_cascades_to_jobs_and_outputs(head_db: PgConnection) -> None:
	with head_db:
		document_id = _insert_upload_document(head_db, uuid.uuid4())
		blog_job = _insert_job(head_db, document_id, status='succeeded')
		translation_job = _insert_job(head_db, document_id, kind='translation', status='succeeded')
		_insert_blog_post(head_db, document_id, blog_job)
		_insert_translated_document(head_db, document_id, translation_job, 'translations/a.pdf')
	with head_db, head_db.cursor() as cur:
		cur.execute('DELETE FROM documents WHERE id = %s', (str(document_id),))
	for table in NEW_TABLES:
		assert _count(head_db, table) == 0


# endregion

# region S3: access


@pytest.mark.parametrize('role', CLIENT_ROLES)
@pytest.mark.parametrize(
	'statement',
	[
		*(f'SELECT * FROM {table}' for table in NEW_TABLES),
		"INSERT INTO documents (id, public_id, source_type, visibility) VALUES (gen_random_uuid(), '2401.00001', 'arxiv', 'public')",
		"UPDATE documents SET title = 'x'",
		"UPDATE generation_jobs SET status = 'succeeded'",
		"INSERT INTO blog_posts (id, document_id, language, content, job_id) VALUES (gen_random_uuid(), gen_random_uuid(), 'ja', 'x', gen_random_uuid())",
		'DELETE FROM translated_documents',
		'DELETE FROM documents',
	],
)
def test_client_roles_cannot_touch_new_tables(
	head_db: PgConnection, role: str, statement: str
) -> None:
	owner_id = uuid.uuid4()
	with head_db:
		_insert_upload_document(head_db, owner_id)

	# Even acting as the owner, clients must go through the server API.
	with pytest.raises(errors.InsufficientPrivilege), head_db, head_db.cursor() as cur:
		cur.execute(f'SET LOCAL ROLE {role}')
		cur.execute("SELECT set_config('request.jwt.claim.sub', %s, true)", (str(owner_id),))
		cur.execute(statement)


@pytest.mark.parametrize('role', CLIENT_ROLES)
@pytest.mark.parametrize(
	'statement',
	[
		f"SELECT pgmq.send('{QUEUE_NAME}', '{{}}'::jsonb)",
		f"SELECT * FROM pgmq.read('{QUEUE_NAME}', 30, 1)",
		f'SELECT * FROM pgmq.q_{QUEUE_NAME}',
	],
)
def test_client_roles_cannot_use_queue(head_db: PgConnection, role: str, statement: str) -> None:
	with pytest.raises(errors.InsufficientPrivilege), head_db, head_db.cursor() as cur:
		cur.execute(f'SET LOCAL ROLE {role}')
		cur.execute(statement)


# endregion
