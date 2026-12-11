import functools
from collections.abc import Callable
from datetime import timedelta

from application.services import RunningGenerationAttemptService
from application.unit_of_works import GenerationJobUnitOfWork
from domain.entities.blog import BlogPost
from domain.value_objects.blog_source_type import BlogSourceType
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

	The delivery count (``read_ct``) numbers the attempt. Taking the job over and recording the
	outcome each happen in a short transaction holding the job's row lock; the handler runs in
	between, outside any transaction.
	"""

	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		handlers: list[IGenerationHandler],
		running_attempt_service: RunningGenerationAttemptService,
		retry_delay: timedelta,
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._handlers = {handler.kind: handler for handler in handlers}
		self._running_attempt_service = running_attempt_service
		self._retry_delay = retry_delay

	async def execute(self, received: ReceivedGenerationMessage) -> None:
		job_id = received.message.generation_id
		attempt = received.read_ct

		# --------------------------------------------------------------
		# 1. Take the job over for this delivery, or settle the message
		# --------------------------------------------------------------
		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.lock(job_id)
			action = GenerationAttemptPolicy.take_over_job_for_delivery(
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

		# --------------------------------------------------------------
		# 2. Run the handler outside any transaction, holding the message
		# --------------------------------------------------------------
		result: GenerationOutput | Exception
		try:
			async with self._running_attempt_service.extend_visibility_while_running(
				received.msg_id, job_id, attempt
			):
				result = await self._handlers[job.kind].generate(
					GenerationRequest(job=job, uploaded_pdf=uploaded_pdf, attempt=attempt),
					functools.partial(
						self._running_attempt_service.record_progress, job_id, attempt
					),
				)
		except GenerationAttemptSupersededError:
			return
		# The worker's boundary: whatever a handler raises is judged by the policy below.
		except Exception as error:
			result = error

		# --------------------------------------------------------------
		# 3. Record the outcome, if this attempt still owns the job
		# --------------------------------------------------------------
		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.lock(job_id)
			# A later delivery took over (or the job is gone): this attempt changes nothing.
			if job is None or not job.is_owned_by(attempt):
				return

			if isinstance(result, Exception):
				failure_action = GenerationAttemptPolicy.retry_or_fail_after_error(
					job, attempt, result
				)
				if failure_action is FailureAction.RETRY:
					await uow.generation_queue.hide(received.msg_id, self._retry_delay)
					return
				await uow.generation_job_repository.save(job)
				await uow.generation_queue.delete(received.msg_id)
				return

			job.succeed(attempt)
			await uow.generation_job_repository.save(job)
			if isinstance(result, BlogOutput):
				await uow.generation_output_repository.save_blog_post(
					job,
					BlogPost(
						paper_id=uploaded_pdf.pdf_id.root,
						title=result.title,
						summary=result.summary,
						authors=result.authors,
						content=result.content,
						source_type=BlogSourceType('pdf'),
						user_id=uploaded_pdf.owner_id,
						created_at=job.created_at,
						updated_at=job.finished_at or job.created_at,
					),
				)
			else:
				await uow.generation_output_repository.save_translation(job, result.object_key)
			await uow.generation_queue.delete(received.msg_id)
