import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from application.unit_of_works import GenerationJobUnitOfWork
from application.usecase.process_generation_message import ProcessGenerationMessageUseCase

logger = logging.getLogger(__name__)


class GenerationQueueDrainStopReason(StrEnum):
	QUEUE_EMPTY = 'queue_empty'
	TIME_BUDGET_REACHED = 'time_budget_reached'


class GenerationQueueDrainResult(BaseModel):
	model_config = ConfigDict(frozen=True)

	processed_messages: int
	stop_reason: GenerationQueueDrainStopReason


class DrainGenerationQueueUseCase:
	"""Process generation messages one at a time until the queue is empty or the time budget runs out.

	One call is one worker run, started over HTTP. The budget ends the run before the caller's
	request timeout: a message still being processed then is cut off and, once its visibility
	timeout passes, delivered again to a later run (#116).
	"""

	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		process_message: ProcessGenerationMessageUseCase,
		visibility_timeout: timedelta,
		time_budget: timedelta,
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._process_message = process_message
		self._visibility_timeout = visibility_timeout
		self._time_budget = time_budget

	async def process_next_message(self) -> bool:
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

	async def execute(self) -> GenerationQueueDrainResult:
		processed_messages = 0
		time_budget = asyncio.timeout(self._time_budget.total_seconds())
		try:
			async with time_budget:
				while await self.process_next_message():
					processed_messages += 1
		except TimeoutError:
			# A timeout from inside (e.g. the database) is a failure of the run, not its end.
			if not time_budget.expired():
				raise
			logger.info('Generation worker run reached its time budget')
			return GenerationQueueDrainResult(
				processed_messages=processed_messages,
				stop_reason=GenerationQueueDrainStopReason.TIME_BUDGET_REACHED,
			)
		return GenerationQueueDrainResult(
			processed_messages=processed_messages,
			stop_reason=GenerationQueueDrainStopReason.QUEUE_EMPTY,
		)
