import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import timedelta

from application.unit_of_works import GenerationJobUnitOfWork
from domain.errors import GenerationAttemptSupersededError
from domain.gateways import ProgressReporter


class GenerationAttemptKeeper:
	"""Keeps a running attempt alive while its handler works outside any transaction.

	A heartbeat extends the message's visibility timeout while the attempt owns the job, and
	progress reports go through the job entity in their own short transactions. Leaving the
	context stops the heartbeat and waits for it, so it can no longer overwrite the visibility
	the caller sets next.
	"""

	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		visibility_timeout: timedelta,
		heartbeat_interval: timedelta,
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._visibility_timeout = visibility_timeout
		self._heartbeat_interval = heartbeat_interval

	@asynccontextmanager
	async def keep(
		self, msg_id: int, job_id: uuid.UUID, attempt: int
	) -> AsyncIterator[ProgressReporter]:
		async def report_progress(progress: int) -> None:
			async with self._generation_job_unit_of_work() as uow:
				job = await uow.generation_job_repository.lock(job_id)
				if job is None:
					raise GenerationAttemptSupersededError(str(job_id), attempt)
				job.record_progress(attempt, progress)
				await uow.generation_job_repository.save(job)

		heartbeat = asyncio.create_task(self._beat(msg_id, job_id, attempt))
		try:
			yield report_progress
		finally:
			heartbeat.cancel()
			await asyncio.gather(heartbeat, return_exceptions=True)

	async def _beat(self, msg_id: int, job_id: uuid.UUID, attempt: int) -> None:
		while True:
			await asyncio.sleep(self._heartbeat_interval.total_seconds())
			async with self._generation_job_unit_of_work() as uow:
				job = await uow.generation_job_repository.find_by_id(job_id)
				if job is None or not job.is_owned_by(attempt):
					return
				await uow.generation_queue.hide(msg_id, self._visibility_timeout)
