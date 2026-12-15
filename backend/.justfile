gen-oapi:
    uv run python -m scripts.generate_openapi
start:
    uv run uvicorn main:app --host 0.0.0.0 --port 8001 --reload

format:
    uv run ruff check . --fix
    uv run ruff format .

lint:
    uv run ruff check .
    uv run mypy .

migrate:
    uv run alembic upgrade head

rollback:
    uv run alembic downgrade -1

gen-migration name:
    uv run alembic revision --autogenerate -m "{{name}}"

# ローカルの Supabase Vault に、pg_cron が Docker Compose のワーカーを呼ぶための接続先とトークンを登録する
register-local-worker-secrets:
    docker exec -i supabase_db_jaxiv psql -U postgres -d postgres -v ON_ERROR_STOP=1 < scripts/register_local_worker_secrets.sql
