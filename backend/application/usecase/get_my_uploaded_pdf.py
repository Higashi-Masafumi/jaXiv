from pydantic import BaseModel

from application.unit_of_works import UploadedPdfUnitOfWork
from domain.entities import UploadedPdf
from domain.errors import UploadedPdfNotFoundError
from domain.repositories import IUploadedPdfStorageRepository
from domain.value_objects import PdfPaperId, UserId


class UploadedPdfWithViewUrl(BaseModel):
	uploaded_pdf: UploadedPdf
	view_url: str


class GetMyUploadedPdfUseCase:
	"""Return one of the requester's PDFs with a short-lived URL to open the file."""

	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		uploaded_pdf_unit_of_work: UploadedPdfUnitOfWork,
	):
		self._storage = storage
		self._uploaded_pdf_unit_of_work = uploaded_pdf_unit_of_work

	async def execute(self, pdf_id: PdfPaperId, owner_id: UserId) -> UploadedPdfWithViewUrl:
		async with self._uploaded_pdf_unit_of_work as uow:
			uploaded_pdf = await uow.uploaded_pdf_repository.find_by_owner(
				pdf_id=pdf_id, owner_id=owner_id
			)
		# Another user's PDF looks exactly like a missing one.
		if uploaded_pdf is None:
			raise UploadedPdfNotFoundError(str(pdf_id))
		view_url = await self._storage.create_signed_url(
			uploaded_pdf.object_key, UploadedPdf.VIEW_URL_TTL
		)
		return UploadedPdfWithViewUrl(uploaded_pdf=uploaded_pdf, view_url=view_url)
