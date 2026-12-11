from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field

from domain.entities.generation_job import GenerationJob
from domain.entities.uploaded_pdf import UploadedPdf
from domain.value_objects.generation_kind import GenerationKind

# Reports progress (0-100). Raises GenerationAttemptSupersededError once a newer attempt owns
# the generation, so a stale attempt stops instead of working on.
ProgressReporter = Callable[[int], Awaitable[None]]


class GenerationRequest(BaseModel):
	"""What a handler gets: the job, its owner's source PDF and the attempt it runs as."""

	model_config = ConfigDict(frozen=True)

	job: GenerationJob
	uploaded_pdf: UploadedPdf
	attempt: int


class BlogOutput(BaseModel):
	model_config = ConfigDict(frozen=True)

	content: str
	title: str = ''
	summary: str = ''
	authors: list[str] = Field(default_factory=list)


class TranslationOutput(BaseModel):
	"""A translated PDF the handler already stored privately.

	The key should be unique per attempt, so a stale attempt never overwrites the file the
	committed result points at.
	"""

	model_config = ConfigDict(frozen=True)

	object_key: str


GenerationOutput = BlogOutput | TranslationOutput


class IGenerationHandler(ABC):
	"""Produces one kind of output. Raise ``PermanentGenerationError`` for failures another
	attempt cannot fix; any other error is treated as transient and retried."""

	@property
	@abstractmethod
	def kind(self) -> GenerationKind: ...

	@abstractmethod
	async def generate(
		self, request: GenerationRequest, report_progress: ProgressReporter
	) -> GenerationOutput: ...
