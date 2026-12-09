import asyncio
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import ClassVar

from application.unit_of_works import GenerationJobUnitOfWork
from domain.entities import GenerationJob
from domain.errors import (
	GenerationAttemptSupersededError,
	PermanentGenerationError,
	RetryableGenerationError,
)
from domain.gateways import (
	BlogOutput,
	GenerationRequest,
	IGenerationHandler,
	ReceivedGenerationMessage,
)


class ProcessGenerationMessageUseCase:
	"""Run one delivery of a generation message and commit its outcome at most once.

	The delivery count (``read_ct``) is the attempt number. Only the attempt that currently owns
	the job can report progress, record a result or failure, and delete the message, and it does
	the last three in one transaction. The handler runs outside any transaction while a heartbeat
	keeps the message hidden.
	"""

	ATTEMPTS_EXHAUSTED: ClassVar[tuple[str, str]] = (
		'attempts_exhausted',
		'処理が途中で止まる状態が続いたため、生成を中止しました。もう一度お試しください。',
	)
	HANDLER_UNAVAILABLE: ClassVar[tuple[str, str]] = (
		'handler_unavailable',
		'この種類の生成は現在利用できません。',
	)
	UNEXPECTED: ClassVar[tuple[str, str]] = (
		'unexpected',
		'一時的なエラーで生成に失敗しました。もう一度お試しください。',
	)

	def __init__(
		self,
		generation_job_unit_of_work: Callable[[], GenerationJobUnitOfWork],
		handlers: list[IGenerationHandler],
		visibility_timeout: timedelta,
		heartbeat_interval: timedelta,
		retry_delay: timedelta,
	):
		# A factory: the heartbeat and progress reports need their own transactions while the
		# handler runs.
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._handlers = {handler.kind: handler for handler in handlers}
		self._visibility_timeout = visibility_timeout
		self._heartbeat_interval = heartbeat_interval
		self._retry_delay = retry_delay

	async def execute(self, received: ReceivedGenerationMessage) -> None:
		job_id = received.message.generation_id
		attempt = received.read_ct
		async with self._generation_job_unit_of_work() as uow:
			job = await uow.generation_job_repository.claim(job_id, attempt)
			if job is None:
				# Finished (e.g. redelivered right after the commit) or unknown: drop the message.
				# Owned by a newer attempt: leave the message to it.
				current = await uow.generation_job_repository.find_by_id(job_id)
				if current is None or current.is_finished:
					await uow.generation_queue.delete(received.msg_id)
				return
			if attempt > GenerationJob.MAX_ATTEMPTS:
				await self._fail(uow, received, *self.ATTEMPTS_EXHAUSTED)
				return
			handler = self._handlers.get(job.kind)
			if handler is None:
				await self._fail(uow, received, *self.HANDLER_UNAVAILABLE)
				return
			uploaded_pdf = await uow.uploaded_pdf_repository.find_by_id(job.document_id)
			if uploaded_pdf is None:
				# The document was deleted, and its jobs with it.
				await uow.generation_queue.delete(received.msg_id)
				return

		async def report_progress(progress: int) -> None:
			async with self._generation_job_unit_of_work() as progress_uow:
				if not await progress_uow.generation_job_repository.update_progress(
					job_id, attempt, progress
				):
					raise GenerationAttemptSupersededError(str(job_id), attempt)

		heartbeat = asyncio.create_task(self._keep_hidden(received.msg_id, job_id, attempt))
		try:
			output = await handler.generate(
				GenerationRequest(job=job, uploaded_pdf=uploaded_pdf, attempt=attempt),
				report_progress,
			)
		except GenerationAttemptSupersededError:
			return
		except PermanentGenerationError as e:
			async with self._generation_job_unit_of_work() as uow:
				await self._fail(uow, received, e.code, e.user_message)
			return
		# The worker's boundary: whatever else a handler raises is a transient failure.
		except Exception as e:
			error = (
				e
				if isinstance(e, RetryableGenerationError)
				else RetryableGenerationError(*self.UNEXPECTED)
			)
			async with self._generation_job_unit_of_work() as uow:
				if attempt >= GenerationJob.MAX_ATTEMPTS:
					await self._fail(uow, received, error.code, error.user_message)
					return
				if await uow.generation_job_repository.is_current_attempt(job_id, attempt):
					await uow.generation_queue.hide(received.msg_id, self._retry_delay)
			return
		finally:
			heartbeat.cancel()

		async with self._generation_job_unit_of_work() as uow:
			if not await uow.generation_job_repository.complete(job_id, attempt):
				return
			if isinstance(output, BlogOutput):
				await uow.generation_output_repository.save_blog_post(job, output.content)
			else:
				await uow.generation_output_repository.save_translation(job, output.object_key)
			await uow.generation_queue.delete(received.msg_id)

	async def _fail(
		self,
		uow: GenerationJobUnitOfWork,
		received: ReceivedGenerationMessage,
		code: str,
		user_message: str,
	) -> None:
		"""Record the failure and drop the message, in the caller's transaction, if still owner."""
		if await uow.generation_job_repository.fail(
			received.message.generation_id, received.read_ct, code, user_message
		):
			await uow.generation_queue.delete(received.msg_id)

	async def _keep_hidden(self, msg_id: int, job_id: uuid.UUID, attempt: int) -> None:
		"""Extend the visibility timeout while this attempt owns the job."""
		while True:
			await asyncio.sleep(self._heartbeat_interval.total_seconds())
			async with self._generation_job_unit_of_work() as uow:
				if not await uow.generation_job_repository.is_current_attempt(job_id, attempt):
					return
				await uow.generation_queue.hide(msg_id, self._visibility_timeout)
