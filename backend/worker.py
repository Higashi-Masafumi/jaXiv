"""Generation worker process: ``python -m worker``.

Runs apart from the web API, takes one generation message at a time from the PGMQ
``generation`` queue, and stops after the current message on SIGTERM or SIGINT.
"""

import asyncio
import logging
import signal
from collections.abc import Callable
from datetime import timedelta

from application.services import RunningGenerationAttemptService
from application.unit_of_works import GenerationJobUnitOfWork
from application.usecase import ProcessGenerationMessageUseCase
from domain.gateways import IGenerationHandler
from infrastructure.generation import get_generation_config
from infrastructure.postgres import PostgresGenerationJobUnitOfWork, create_async_session_factory

logger = logging.getLogger(__name__)


class GenerationWorker:
	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		process_message: ProcessGenerationMessageUseCase,
		visibility_timeout: timedelta,
		poll_interval: timedelta,
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._process_message = process_message
		self._visibility_timeout = visibility_timeout
		self._poll_interval = poll_interval

	async def run_once(self) -> bool:
		"""Process the next message; ``False`` when the queue had none."""
		async with self._generation_job_unit_of_work() as uow:
			received = await uow.generation_queue.read(self._visibility_timeout)
		if received is None:
			return False
		logger.info(
			'Processing generation %s (delivery %d)',
			received.message.generation_id,
			received.read_ct,
		)
		await self._process_message.execute(received)
		return True

	async def run_until(self, stop: asyncio.Event) -> None:
		while not stop.is_set():
			if await self.run_once():
				continue
			try:
				await asyncio.wait_for(stop.wait(), timeout=self._poll_interval.total_seconds())
			except TimeoutError:
				continue


async def main() -> None:
	config = get_generation_config()
	session_factory = create_async_session_factory()

	def unit_of_work() -> GenerationJobUnitOfWork:
		return PostgresGenerationJobUnitOfWork(session_factory=session_factory)

	# The blog (#118) and translation (#117) handlers are connected here.
	handlers: list[IGenerationHandler] = []
	visibility_timeout = timedelta(seconds=config.worker_visibility_timeout_seconds)
	worker = GenerationWorker(
		generation_job_unit_of_work=unit_of_work,
		process_message=ProcessGenerationMessageUseCase(
			generation_job_unit_of_work=unit_of_work,
			handlers=handlers,
			running_attempt_service=RunningGenerationAttemptService(
				generation_job_unit_of_work=unit_of_work,
				visibility_timeout=visibility_timeout,
				visibility_extension_interval=timedelta(
					seconds=config.worker_visibility_extension_interval_seconds
				),
			),
			retry_delay=timedelta(seconds=config.worker_retry_delay_seconds),
		),
		visibility_timeout=visibility_timeout,
		poll_interval=timedelta(seconds=config.worker_poll_interval_seconds),
	)
	stop = asyncio.Event()
	loop = asyncio.get_running_loop()
	for sig in (signal.SIGTERM, signal.SIGINT):
		loop.add_signal_handler(sig, stop.set)
	logger.info('Generation worker started (handlers: %s)', [h.kind.value for h in handlers])
	await worker.run_until(stop)
	logger.info('Generation worker stopped')


if __name__ == '__main__':
	logging.basicConfig(level=logging.INFO)
	asyncio.run(main())
