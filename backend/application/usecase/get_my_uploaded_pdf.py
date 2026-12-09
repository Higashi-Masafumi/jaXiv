from pydantic import BaseModel

from domain.entities import UploadedPdf
from domain.errors import UploadedPdfNotFoundError
from application.usecase.generation_view import GenerationView, to_generation_views
from domain.repositories import (
	IGenerationJobRepository,
	IUploadedPdfRepository,
	IUploadedPdfStorageRepository,
)
from domain.value_objects import PdfPaperId, UserId


class UploadedPdfWithViewUrl(BaseModel):
	uploaded_pdf: UploadedPdf
	view_url: str
	generations: list[GenerationView]


class GetMyUploadedPdfUseCase:
	"""Return one of the requester's PDFs with a short-lived URL to open the file, and the
	latest state of each generation kind."""

	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		uploaded_pdf_repository: IUploadedPdfRepository,
		generation_job_repository: IGenerationJobRepository,
	):
		self._storage = storage
		self._uploaded_pdf_repository = uploaded_pdf_repository
		self._generation_job_repository = generation_job_repository

	async def execute(self, pdf_id: PdfPaperId, owner_id: UserId) -> UploadedPdfWithViewUrl:
		uploaded_pdf = await self._uploaded_pdf_repository.find_by_owner(
			pdf_id=pdf_id, owner_id=owner_id
		)
		# Another user's PDF looks exactly like a missing one.
		if uploaded_pdf is None:
			raise UploadedPdfNotFoundError(str(pdf_id))
		view_url = await self._storage.create_signed_url(
			uploaded_pdf.object_key, UploadedPdf.VIEW_URL_TTL
		)
		states = await self._generation_job_repository.find_latest_states([uploaded_pdf.id])
		return UploadedPdfWithViewUrl(
			uploaded_pdf=uploaded_pdf,
			view_url=view_url,
			generations=await to_generation_views(states, self._storage),
		)
