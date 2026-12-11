import uuid
from datetime import UTC, datetime
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domain.errors import DomainError, GenerationAttemptSupersededError
from domain.value_objects.blog_generation_attempt import BlogGenerationAttempt
from domain.value_objects.generation_job_status import GenerationJobStatus
from domain.value_objects.generation_kind import GenerationKind
from domain.value_objects.language_code import LanguageCode
from domain.value_objects.user_id import UserId


class InvalidGenerationProgressError(DomainError):
	"""Raised when a job's progress is outside 0-100."""

	def __init__(self, value: int):
		super().__init__(f'Invalid generation progress: {value}')
		self.value = value


class InvalidGenerationAttemptError(DomainError):
	"""Raised when a job's attempt number is negative."""

	def __init__(self, value: int):
		super().__init__(f'Invalid generation attempt: {value}')
		self.value = value


class GenerationJob(BaseModel):
	"""One request to generate a blog post or a translation of a document.

	Every request keeps its own job. Each delivery of its queue message is an attempt, numbered
	by the delivery count; a later attempt takes the job over, and only the attempt that owns a
	running job may change it. ``msg_id`` is the PGMQ message carrying the job.
	"""

	MAX_PROGRESS: ClassVar[int] = 100
	# Deliveries a generation may use, the first one included, before it fails for good.
	MAX_ATTEMPTS: ClassVar[int] = 3

	# State transitions assign fields, so assignments are validated too (e.g. progress range).
	model_config = ConfigDict(frozen=False, validate_assignment=True)

	id: uuid.UUID
	document_id: uuid.UUID
	kind: GenerationKind
	language: LanguageCode = Field(default=LanguageCode(LanguageCode.JAPANESE))
	requested_by: UserId
	status: GenerationJobStatus = GenerationJobStatus.QUEUED
	progress: int = 0
	attempt: int = 0
	msg_id: int | None = None
	error_code: str | None = None
	error_message: str | None = None
	created_at: datetime
	started_at: datetime | None = None
	finished_at: datetime | None = None

	@field_validator('progress')
	@classmethod
	def validate_progress(cls, v: int) -> int:
		if not 0 <= v <= cls.MAX_PROGRESS:
			raise InvalidGenerationProgressError(v)
		return v

	@field_validator('attempt')
	@classmethod
	def validate_attempt(cls, v: int) -> int:
		if v < 0:
			raise InvalidGenerationAttemptError(v)
		return v

	@classmethod
	def request(
		cls, document_id: uuid.UUID, kind: GenerationKind, requested_by: UserId
	) -> 'GenerationJob':
		"""A new queued job; its ID is the generation ID handed to the client."""
		return cls(
			id=uuid.uuid4(),
			document_id=document_id,
			kind=kind,
			requested_by=requested_by,
			created_at=datetime.now(UTC),
		)

	@staticmethod
	def should_request_new(latest: 'GenerationJob | None', retry_failed: bool) -> bool:
		"""Only a first request, or an explicit retry of a failed job, starts a new generation.

		``retry_failed`` is the requester's explicit wish to rerun a failed generation; it has
		no effect while the latest job is waiting, running or succeeded.

		Otherwise the latest job (waiting, running, succeeded or failed) is the answer.
		"""
		if latest is None:
			return True
		return latest.status == GenerationJobStatus.FAILED and retry_failed

	@property
	def is_in_progress(self) -> bool:
		return self.status in (GenerationJobStatus.QUEUED, GenerationJobStatus.RUNNING)

	@property
	def is_finished(self) -> bool:
		return self.status in (GenerationJobStatus.SUCCEEDED, GenerationJobStatus.FAILED)

	@property
	def published_blog_attempt(self) -> BlogGenerationAttempt | None:
		"""Only a succeeded blog job exposes the index and figures of its winning attempt."""
		if self.kind != GenerationKind.BLOG or self.status != GenerationJobStatus.SUCCEEDED:
			return None
		return BlogGenerationAttempt(job_id=self.id, attempt=self.attempt)

	def can_be_taken_by(self, attempt: int) -> bool:
		"""Whether a delivery numbered ``attempt`` may take the job over."""
		return not self.is_finished and self.attempt < attempt

	def is_owned_by(self, attempt: int) -> bool:
		return self.status == GenerationJobStatus.RUNNING and self.attempt == attempt

	def begin_attempt(self, attempt: int) -> None:
		if not self.can_be_taken_by(attempt):
			raise GenerationAttemptSupersededError(str(self.id), attempt)
		self.status = GenerationJobStatus.RUNNING
		self.attempt = attempt
		self.started_at = self.started_at or datetime.now(UTC)

	def record_progress(self, attempt: int, progress: int) -> None:
		self._ensure_owned_by(attempt)
		self.progress = progress

	def succeed(self, attempt: int) -> None:
		self._ensure_owned_by(attempt)
		self.status = GenerationJobStatus.SUCCEEDED
		self.progress = self.MAX_PROGRESS
		self.finished_at = datetime.now(UTC)

	def fail(self, attempt: int, code: str, user_message: str) -> None:
		self._ensure_owned_by(attempt)
		self.status = GenerationJobStatus.FAILED
		self.error_code = code
		self.error_message = user_message
		self.finished_at = datetime.now(UTC)

	def has_attempts_left(self, attempt: int) -> bool:
		"""Whether another delivery may follow ``attempt``."""
		return attempt < self.MAX_ATTEMPTS

	def _ensure_owned_by(self, attempt: int) -> None:
		if not self.is_owned_by(attempt):
			raise GenerationAttemptSupersededError(str(self.id), attempt)
