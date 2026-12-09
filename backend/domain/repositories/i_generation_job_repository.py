import uuid
from abc import ABC, abstractmethod
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from domain.entities.generation_job import GenerationJob
from domain.value_objects.generation_kind import GenerationKind
from domain.value_objects.language_code import LanguageCode
from domain.value_objects.user_id import UserId


class GenerationState(BaseModel):
	"""Latest job of one kind for a document, with the output it produced if it succeeded."""

	model_config = ConfigDict(frozen=True)

	job: GenerationJob
	blog_post_id: uuid.UUID | None = None
	translation_object_key: str | None = None


class IGenerationJobRepository(ABC):
	"""Repository for generation requests and the current state of each kind."""

	@abstractmethod
	async def find_latest_state(
		self, document_id: uuid.UUID, kind: GenerationKind, language: LanguageCode
	) -> GenerationState | None: ...

	@abstractmethod
	async def find_latest_states(self, document_ids: list[uuid.UUID]) -> list[GenerationState]:
		"""Latest state of every requested kind, for each of the documents."""
		...

	@abstractmethod
	async def add_unless_active(self, job: GenerationJob) -> GenerationState:
		"""Insert ``job`` unless the same document, kind and language already has one waiting
		or running, and return the resulting state.

		When another job blocked the insert, the latest state of that document, kind and
		language is returned instead. That job may have finished in the meantime, so the state
		can be terminal and carry its output. Concurrent requests thus share one job.
		"""
		...

	@abstractmethod
	async def set_msg_id(self, job_id: uuid.UUID, msg_id: int) -> None: ...

	@abstractmethod
	async def count_requested_since(self, user_id: UserId, since: datetime) -> int: ...

	@abstractmethod
	async def find_by_id(self, job_id: uuid.UUID) -> GenerationJob | None: ...

	@abstractmethod
	async def claim(self, job_id: uuid.UUID, attempt: int) -> GenerationJob | None:
		"""Make ``attempt`` the owner of a waiting or running job and mark it running.

		Returns ``None`` when the job is finished, unknown, or already owned by this or a later
		attempt.
		"""
		...

	@abstractmethod
	async def is_current_attempt(self, job_id: uuid.UUID, attempt: int) -> bool:
		"""Whether ``attempt`` still owns the running job."""
		...

	@abstractmethod
	async def update_progress(self, job_id: uuid.UUID, attempt: int, progress: int) -> bool:
		"""Record progress if ``attempt`` still owns the running job; ``False`` otherwise."""
		...

	@abstractmethod
	async def complete(self, job_id: uuid.UUID, attempt: int) -> bool:
		"""Mark the job succeeded if ``attempt`` still owns it; ``False`` otherwise."""
		...

	@abstractmethod
	async def fail(self, job_id: uuid.UUID, attempt: int, code: str, user_message: str) -> bool:
		"""Mark the job failed with its reason if ``attempt`` still owns it; ``False`` otherwise."""
		...
