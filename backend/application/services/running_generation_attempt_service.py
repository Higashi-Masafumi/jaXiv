import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import timedelta

from application.unit_of_works import GenerationJobUnitOfWork
from domain.errors import GenerationAttemptSupersededError


class RunningGenerationAttemptService:
	"""Supports an attempt while its handler runs outside any transaction.

	It records the progress the handler reports, and keeps the queue message hidden from other
	workers for as long as the attempt still owns the job.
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

	async def record_progress(self, job_id: uuid.UUID, attempt: int, progress: int) -> None:
		"""Save the progress through the job, which rejects an attempt that no longer owns it."""
		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.lock(job_id)
			if job is None:
				raise GenerationAttemptSupersededError(str(job_id), attempt)
			job.record_progress(attempt, progress)
			await uow.generation_job_repository.save(job)

	@asynccontextmanager
	async def extend_visibility_while_running(
		self, msg_id: int, job_id: uuid.UUID, attempt: int
	) -> AsyncIterator[None]:
		"""Push the message's visibility timeout back every heartbeat interval inside the block.

		On leaving, the heartbeat is stopped and awaited, so a late extension can never
		overwrite the visibility the caller sets next (e.g. the delay before a retry).
		"""

		async def extend_visibility_periodically() -> None:
			while True:
				await asyncio.sleep(self._heartbeat_interval.total_seconds())
				async with self._generation_job_unit_of_work() as uow:
					job = await uow.generation_job_repository.find_by_id(job_id)
					# Another attempt took over, or the job ended: stop holding its message.
					if job is None or not job.is_owned_by(attempt):
						return
					await uow.generation_queue.hide(msg_id, self._visibility_timeout)

		heartbeat = asyncio.create_task(extend_visibility_periodically())
		try:
			yield
		finally:
			heartbeat.cancel()
			await asyncio.gather(heartbeat, return_exceptions=True)
