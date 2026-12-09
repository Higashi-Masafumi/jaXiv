import uuid
from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from domain.errors import DomainError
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

	Every request keeps its own job. ``attempt`` and ``msg_id`` identify the worker attempt
	and PGMQ message that currently own the job, so updates from stale attempts can be rejected.
	"""

	MAX_PROGRESS: ClassVar[int] = 100

	model_config = ConfigDict(frozen=False)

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
