from typing import Annotated

from fastapi import APIRouter, Depends

from application.usecase import DrainGenerationQueueUseCase
from controller.schemas.generation import GenerationWorkerRunResponse
from infrastructure.dependencies import (
	get_drain_generation_queue_use_case,
	verify_generation_worker_token,
)

# Served by the worker app (worker.py) only, never by the public API: pg_cron calls it with
# the shared bearer token while the generation queue has messages.
router = APIRouter(dependencies=[Depends(verify_generation_worker_token)])


@router.post('/api/v1/internal/generation-worker/runs', response_model=GenerationWorkerRunResponse)
async def run_generation_worker(
	drain_generation_queue: Annotated[
		DrainGenerationQueueUseCase, Depends(get_drain_generation_queue_use_case)
	],
) -> GenerationWorkerRunResponse:
	"""Process queued generations until the queue is empty or the run's time budget is spent.

	The run does not stop when the caller disconnects: it ends only on one of those two
	conditions, and anything it cut off is delivered again to a later run.
	"""
	result = await drain_generation_queue.execute()
	return GenerationWorkerRunResponse.from_result(result)
