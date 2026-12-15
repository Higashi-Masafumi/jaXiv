"""add generation worker wakeup cron job

Supabase pg_cron checks the generation queue every minute and, while a message is ready for
delivery, calls the worker's run endpoint over pg_net with the shared token kept in Vault.

Revision ID: 92154a966ec9
Revises: d1de354bc9e5
Create Date: 2026-12-15 10:30:56.713015

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '92154a966ec9'
down_revision: Union[str, Sequence[str], None] = 'd1de354bc9e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SCHEMA = 'generation_worker'
WAKEUP_FUNCTION = f'{SCHEMA}.request_run_if_messages_ready()'
CRON_JOB_NAME = 'request-generation-worker-run'
CRON_SCHEDULE = '* * * * *'
CLIENT_ROLES = 'PUBLIC, anon, authenticated'
# Vault keys, registered per environment outside the migrations (backend/README.md): the
# worker's origin (Cloud Run, or the Docker Compose worker locally) and the shared token.
BASE_URL_SECRET = 'generation_worker_base_url'
TOKEN_SECRET = 'generation_worker_token'
RUN_PATH = '/api/v1/internal/generation-worker/runs'
# pg_net only wakes the worker: it gives up waiting after 30 s, long enough for a cold start to
# take the request. The run goes on after that, because Cloud Run counts a request as being
# processed, and keeps its CPU allocated, until the container answers, even once the caller has
# hung up (measured on Cloud Run: a 5-minute run whose caller left after 5 s kept full CPU and
# was logged as 200 after 300 s). Waiting longer would stall pg_net, whose background worker
# takes no further requests, and holds a transaction open, while any request is in flight.
WAKE_REQUEST_TIMEOUT_MILLISECONDS = 30 * 1000
# pg_cron installs only in, and runs jobs from, the database named by cron.database_name
# (`postgres` on Supabase); it refuses any other, such as the integration tests' throwaway
# databases. The job is registered there only.
IN_CRON_DATABASE = "current_database() = current_setting('cron.database_name')"


def upgrade() -> None:
	"""Upgrade schema."""
	op.execute('CREATE EXTENSION IF NOT EXISTS pg_net WITH SCHEMA extensions')
	op.execute(f'CREATE SCHEMA IF NOT EXISTS {SCHEMA}')
	op.execute(f"""
		CREATE OR REPLACE FUNCTION {WAKEUP_FUNCTION}
		RETURNS bigint
		LANGUAGE plpgsql
		SET search_path = ''
		AS $$
		DECLARE
			base_url text;
			token text;
		BEGIN
			-- A message being processed, or waiting out a retry delay, stays hidden until its
			-- visibility timeout: a run started for it now would find nothing to read.
			IF NOT EXISTS (SELECT 1 FROM pgmq.q_generation WHERE vt <= clock_timestamp()) THEN
				RETURN NULL;
			END IF;
			-- STRICT fails the tick (recorded in cron.job_run_details) while a secret is missing,
			-- rather than calling the worker without its token.
			SELECT decrypted_secret INTO STRICT base_url
				FROM vault.decrypted_secrets WHERE name = '{BASE_URL_SECRET}';
			SELECT decrypted_secret INTO STRICT token
				FROM vault.decrypted_secrets WHERE name = '{TOKEN_SECRET}';
			RETURN net.http_post(
				url := base_url || '{RUN_PATH}',
				headers := jsonb_build_object('Authorization', 'Bearer ' || token),
				timeout_milliseconds := {WAKE_REQUEST_TIMEOUT_MILLISECONDS}
			);
		END;
		$$
	""")
	# Only the owner (`postgres`, as whom pg_cron runs the job) may call it.
	op.execute(f'REVOKE ALL ON SCHEMA {SCHEMA} FROM {CLIENT_ROLES}')
	op.execute(f'REVOKE ALL ON FUNCTION {WAKEUP_FUNCTION} FROM {CLIENT_ROLES}')
	op.execute(f"""
		DO $$
		BEGIN
			IF NOT ({IN_CRON_DATABASE}) THEN
				RETURN;
			END IF;
			CREATE EXTENSION IF NOT EXISTS pg_cron;
			-- Scheduling under a name already taken replaces that job, so there stays one.
			PERFORM cron.schedule('{CRON_JOB_NAME}', '{CRON_SCHEDULE}', 'SELECT {WAKEUP_FUNCTION}');
		END
		$$
	""")


def downgrade() -> None:
	"""Downgrade schema."""
	# pg_cron and pg_net stay installed: other jobs and Supabase features may use them.
	op.execute(f"""
		DO $$
		BEGIN
			IF NOT ({IN_CRON_DATABASE}) THEN
				RETURN;
			END IF;
			PERFORM cron.unschedule('{CRON_JOB_NAME}');
		END
		$$
	""")
	op.execute(f'DROP FUNCTION {WAKEUP_FUNCTION}')
	op.execute(f'DROP SCHEMA {SCHEMA}')
