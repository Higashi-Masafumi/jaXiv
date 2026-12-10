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
	"""Rules for one attempt of a generation: whether a delivery may run it, and whether a
	failure is retried or ends the generation."""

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
	def take_over_job_for_delivery(
		cls, job: GenerationJob | None, attempt: int, handler_available: bool
	) -> DeliveryAction:
		"""Make the delivery numbered ``attempt`` the owner of the job, unless it should not run.

		- The job is gone or already finished: the message is stale and can be dropped.
		- A later delivery already owns the job: the message is now theirs to settle.
		- Earlier deliveries kept stopping without a result (e.g. the worker died), and this
		  delivery is past the attempt limit: give up with a reason the owner can read.
		- No handler serves this kind: it cannot run anywhere, so fail it with a reason.
		"""
		# The job is gone or already finished.
		if job is None or job.is_finished:
			return DeliveryAction.DISCARD
		owned_by_a_later_delivery = not job.can_be_taken_by(attempt)
		if owned_by_a_later_delivery:
			return DeliveryAction.LEAVE

		job.begin_attempt(attempt)
		past_the_attempt_limit = attempt > GenerationJob.MAX_ATTEMPTS
		if past_the_attempt_limit:
			job.fail(attempt, *cls.ATTEMPTS_EXHAUSTED)
			return DeliveryAction.FAILED
		if not handler_available:
			job.fail(attempt, *cls.HANDLER_UNAVAILABLE)
			return DeliveryAction.FAILED
		return DeliveryAction.PROCESS

	@classmethod
	def retry_or_fail_after_error(
		cls, job: GenerationJob, attempt: int, error: Exception
	) -> FailureAction:
		"""Decide what an error raised by the handler means for the generation.

		Handlers classify their failures as retryable or permanent; anything else (a bug, an
		unexpected exception) is treated as a transient failure with a generic message. A
		transient failure is retried while the attempt limit allows another delivery;
		otherwise the job fails with the reason, so the owner sees why.
		"""
		classified_error = (
			error
			if isinstance(error, GenerationFailedError)
			else RetryableGenerationError(*cls.UNEXPECTED)
		)
		is_transient = isinstance(classified_error, RetryableGenerationError)
		if is_transient and job.has_attempts_left(attempt):
			return FailureAction.RETRY
		job.fail(attempt, classified_error.code, classified_error.user_message)
		return FailureAction.FAILED
