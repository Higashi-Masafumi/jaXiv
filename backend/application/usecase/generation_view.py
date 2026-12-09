from pydantic import BaseModel

from domain.entities import UploadedPdf
from domain.repositories import GenerationState, IUploadedPdfStorageRepository


class GenerationView(BaseModel):
	"""A generation state as shown to its owner, with a short-lived URL for a translated PDF."""

	state: GenerationState
	translation_url: str | None = None


async def to_generation_views(
	states: list[GenerationState], storage: IUploadedPdfStorageRepository
) -> list[GenerationView]:
	"""Sign a URL for each finished translation; other states need nothing extra."""
	views: list[GenerationView] = []
	for state in states:
		if state.translation_object_key is None:
			views.append(GenerationView(state=state))
			continue
		translation_url = await storage.create_signed_url(
			state.translation_object_key, UploadedPdf.VIEW_URL_TTL
		)
		views.append(GenerationView(state=state, translation_url=translation_url))
	return views
