from collections.abc import Callable
from datetime import timedelta

from application.services import GenerationAttemptKeeper
from application.unit_of_works import GenerationJobUnitOfWork
from domain.errors import GenerationAttemptSupersededError, UploadedPdfNotFoundError
from domain.gateways import (
	BlogOutput,
	GenerationOutput,
	GenerationRequest,
	IGenerationHandler,
	ReceivedGenerationMessage,
)
from domain.services import DeliveryAction, FailureAction, GenerationAttemptPolicy


class ProcessGenerationMessageUseCase:
	"""Run one delivery of a generation message and commit its outcome at most once.

	1. Start: take the job over for this attempt (or drop / leave the message), in a short
	   transaction holding the job's row lock.
	2. Run: the handler works outside any transaction while the keeper holds the message.
	3. Finish: if this attempt still owns the job, record the result or failure and settle
	   the message, again in one short locked transaction.
	"""

	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		handlers: list[IGenerationHandler],
		attempt_keeper: GenerationAttemptKeeper,
		retry_delay: timedelta,
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._handlers = {handler.kind: handler for handler in handlers}
		self._attempt_keeper = attempt_keeper
		self._retry_delay = retry_delay

	async def execute(self, received: ReceivedGenerationMessage) -> None:
		job_id = received.message.generation_id
		attempt = received.read_ct

		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.lock(job_id)
			action = GenerationAttemptPolicy.start(
				job, attempt, handler_available=job is not None and job.kind in self._handlers
			)
			if action is DeliveryAction.LEAVE:
				return
			if action is DeliveryAction.DISCARD or job is None:
				await uow.generation_queue.delete(received.msg_id)
				return
			await uow.generation_job_repository.save(job)
			if action is DeliveryAction.FAILED:
				await uow.generation_queue.delete(received.msg_id)
				return
			uploaded_pdf = await uow.uploaded_pdf_repository.find_by_id(job.document_id)
			# The job's foreign key keeps its document while the row is locked.
			if uploaded_pdf is None:
				raise UploadedPdfNotFoundError(str(received.message.pdf_id))

		result: GenerationOutput | Exception
		try:
			async with self._attempt_keeper.keep(received.msg_id, job_id, attempt) as report:
				result = await self._handlers[job.kind].generate(
					GenerationRequest(job=job, uploaded_pdf=uploaded_pdf, attempt=attempt), report
				)
		except GenerationAttemptSupersededError:
			return
		# The worker's boundary: whatever a handler raises is settled by the policy.
		except Exception as error:
			result = error

		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.lock(job_id)
			# A later delivery took over (or the job is gone): this attempt changes nothing.
			if job is None or not job.is_owned_by(attempt):
				return
			if isinstance(result, Exception):
				if (
					GenerationAttemptPolicy.settle_failure(job, attempt, result)
					is FailureAction.RETRY
				):
					await uow.generation_queue.hide(received.msg_id, self._retry_delay)
					return
				await uow.generation_job_repository.save(job)
				await uow.generation_queue.delete(received.msg_id)
				return
			job.succeed(attempt)
			await uow.generation_job_repository.save(job)
			if isinstance(result, BlogOutput):
				await uow.generation_output_repository.save_blog_post(job, result.content)
			else:
				await uow.generation_output_repository.save_translation(job, result.object_key)
			await uow.generation_queue.delete(received.msg_id)
