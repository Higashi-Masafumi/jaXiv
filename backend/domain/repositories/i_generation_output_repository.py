from abc import ABC, abstractmethod

from domain.entities.generation_job import GenerationJob


class IGenerationOutputRepository(ABC):
	"""Current outputs: one blog post and one translated PDF per document and language."""

	@abstractmethod
	async def save_blog_post(self, job: GenerationJob, content: str) -> None:
		"""Make ``content`` the current blog post of the job's document and language."""
		...

	@abstractmethod
	async def save_translation(
		self, job: GenerationJob, object_key: str, untranslated_pages: list[int] | None = None
	) -> None:
		"""Make ``object_key`` the current translated PDF of the job's document and language."""
		...
