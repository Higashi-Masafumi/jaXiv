from pydantic import BaseModel

from domain.entities import UploadedPdf
from domain.repositories import GenerationState, IUploadedPdfStorageRepository


class GenerationView(BaseModel):
	"""A generation state as shown to its owner, with a short-lived URL for a translated PDF."""

	state: GenerationState
	translation_url: str | None = None


class GenerationViewService:
	"""Turns generation states into what their owner sees, for every use case that shows them.

	Only a finished translation needs more than its state: a signed URL to open the PDF.
	"""

	def __init__(self, storage: IUploadedPdfStorageRepository):
		self._storage = storage

	async def to_views(self, states: list[GenerationState]) -> list[GenerationView]:
		views: list[GenerationView] = []
		for state in states:
			if state.translation_object_key is None:
				views.append(GenerationView(state=state))
				continue
			translation_url = await self._storage.create_signed_url(
				state.translation_object_key, UploadedPdf.VIEW_URL_TTL
			)
			views.append(GenerationView(state=state, translation_url=translation_url))
		return views
