from enum import Enum
from typing import ClassVar

from domain.entities.generation_job import GenerationJob
from domain.errors import GenerationFailedError, RetryableGenerationError


class DeliveryAction(Enum):
	"""What to do with a delivered generation message."""

	PROCESS = 'process'  # run the handler as the new owner
	DISCARD = 'discard'  # the job is gone or finished: drop the message
	LEAVE = 'leave'  # a later delivery owns the job: leave the message to it
	FAILED = 'failed'  # the job was failed on arrival: drop the message


class FailureAction(Enum):
	RETRY = 'retry'  # show the message again after a delay; the job stays running
	FAILED = 'failed'  # the job was failed for good: drop the message


class GenerationAttemptPolicy:
	"""Rules for one attempt of a generation: whether to run it, and how a failure ends."""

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

	@classmethod
	def start(
		cls, job: GenerationJob | None, attempt: int, handler_available: bool
	) -> DeliveryAction:
		"""Take the job over for ``attempt``, or fail it on arrival when it cannot run."""
		if job is None or job.is_finished:
			return DeliveryAction.DISCARD
		if not job.can_be_taken_by(attempt):
			return DeliveryAction.LEAVE
		job.begin_attempt(attempt)
		# Earlier deliveries stopped without a result (e.g. the worker died) too many times.
		if attempt > GenerationJob.MAX_ATTEMPTS:
			job.fail(attempt, *cls.ATTEMPTS_EXHAUSTED)
			return DeliveryAction.FAILED
		if not handler_available:
			job.fail(attempt, *cls.HANDLER_UNAVAILABLE)
			return DeliveryAction.FAILED
		return DeliveryAction.PROCESS

	@classmethod
	def settle_failure(cls, job: GenerationJob, attempt: int, error: Exception) -> FailureAction:
		"""Retry a transient failure while attempts are left; otherwise fail the job with its
		reason. Errors a handler did not classify count as transient."""
		failure = (
			error
			if isinstance(error, GenerationFailedError)
			else RetryableGenerationError(*cls.UNEXPECTED)
		)
		if isinstance(failure, RetryableGenerationError) and job.has_attempts_left(attempt):
			return FailureAction.RETRY
		job.fail(attempt, failure.code, failure.user_message)
		return FailureAction.FAILED
