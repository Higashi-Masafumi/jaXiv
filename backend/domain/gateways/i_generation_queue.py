import uuid
from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from domain.value_objects.generation_kind import GenerationKind
from domain.value_objects.pdf_paper_id import PdfPaperId


class GenerationMessage(BaseModel):
	"""What a worker is told: IDs only. The job row is the source of truth."""

	model_config = ConfigDict(frozen=True)

	pdf_id: PdfPaperId
	kind: GenerationKind
	generation_id: uuid.UUID


class IGenerationQueue(ABC):
	"""Durable queue the generation workers consume."""

	@abstractmethod
	async def send(self, message: GenerationMessage) -> int:
		"""Enqueue ``message`` in the caller's transaction and return its message ID."""
		...
