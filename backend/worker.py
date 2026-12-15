"""Generation worker service: ``uvicorn worker:app``.

Runs apart from the web API, on Cloud Run in production. Each authorized request to its run
endpoint processes the PGMQ ``generation`` queue until it is empty or the run's time budget is
spent; Supabase pg_cron sends that request while the queue has messages.

A run must go on after pg_net stops waiting for the response, so this app adds no middleware
that watches for the caller's disconnect (such as the API's ``BaseHTTPMiddleware``-based
exception handler).
"""

import logging

from dotenv import load_dotenv
from fastapi import FastAPI

from controller.generation_worker import router

load_dotenv()

logging.basicConfig(
	level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

app = FastAPI(title='jaXiv generation worker', version='0.1.0')
app.include_router(router)
