import uuid
from abc import ABC, abstractmethod
from datetime import timedelta

from pydantic import BaseModel, ConfigDict

from domain.value_objects.generation_kind import GenerationKind
from domain.value_objects.pdf_paper_id import PdfPaperId


class GenerationMessage(BaseModel):
	"""What a worker is told: IDs only. The job row is the source of truth."""

	model_config = ConfigDict(frozen=True)

	pdf_id: PdfPaperId
	kind: GenerationKind
	generation_id: uuid.UUID


class ReceivedGenerationMessage(BaseModel):
	"""A message handed to a worker. ``read_ct`` counts its deliveries, this one included."""

	model_config = ConfigDict(frozen=True)

	msg_id: int
	read_ct: int
	message: GenerationMessage


class IGenerationQueue(ABC):
	"""Durable queue the generation workers consume. Every call joins the caller's transaction."""

	@abstractmethod
	async def send(self, message: GenerationMessage) -> int:
		"""Enqueue ``message`` in the caller's transaction and return its message ID."""
		...

	@abstractmethod
	async def read(self, visibility_timeout: timedelta) -> ReceivedGenerationMessage | None:
		"""Take the next visible message and hide it for ``visibility_timeout``."""
		...

	@abstractmethod
	async def hide(self, msg_id: int, visibility_timeout: timedelta) -> None:
		"""Keep the message hidden for ``visibility_timeout`` from now (zero shows it again)."""
		...

	@abstractmethod
	async def delete(self, msg_id: int) -> None: ...
