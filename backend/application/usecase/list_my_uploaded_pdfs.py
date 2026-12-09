from pydantic import BaseModel

from application.unit_of_works import UploadedPdfUnitOfWork
from domain.entities import UploadedPdf
from domain.value_objects import UserId


class PaginatedUploadedPdfs(BaseModel):
	items: list[UploadedPdf]
	total: int
	page: int
	page_size: int
	total_pages: int


class ListMyUploadedPdfsUseCase:
	"""List the requester's own uploaded PDFs, newest first."""

	def __init__(self, uploaded_pdf_unit_of_work: UploadedPdfUnitOfWork):
		self._uploaded_pdf_unit_of_work = uploaded_pdf_unit_of_work

	async def execute(self, owner_id: UserId, page: int, page_size: int) -> PaginatedUploadedPdfs:
		async with self._uploaded_pdf_unit_of_work as uow:
			items = await uow.uploaded_pdf_repository.find_all_by_owner(
				owner_id=owner_id, page=page, page_size=page_size
			)
			total = await uow.uploaded_pdf_repository.count_all_by_owner(owner_id=owner_id)
		return PaginatedUploadedPdfs(
			items=items,
			total=total,
			page=page,
			page_size=page_size,
			total_pages=(total + page_size - 1) // page_size,
		)
