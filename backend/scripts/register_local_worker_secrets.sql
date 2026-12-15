-- Point the local pg_cron wake-up (generation_worker.request_run_if_messages_ready) at the
-- Docker Compose worker. These are local-only values, the same as docker-compose.yml's worker:
-- never put the production ones here (backend/README.md). Safe to run again.
DO $$
DECLARE
	secret record;
BEGIN
	FOR secret IN
		SELECT * FROM (VALUES
			-- Seen from the Supabase database container, the worker is on the host's port 8002.
			('generation_worker_base_url', 'http://host.docker.internal:8002'),
			('generation_worker_token', 'local-generation-worker-token')
		) AS local_secret (name, value)
	LOOP
		PERFORM vault.update_secret(id, secret.value) FROM vault.secrets WHERE name = secret.name;
		IF NOT FOUND THEN
			PERFORM vault.create_secret(secret.value, secret.name);
		END IF;
	END LOOP;
END
$$;
