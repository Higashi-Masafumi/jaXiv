from pydantic import BaseModel

from domain.entities import UploadedPdf
from domain.repositories import GenerationState, IGenerationJobRepository, IUploadedPdfRepository
from domain.value_objects import UserId


class PaginatedUploadedPdfs(BaseModel):
	items: list[UploadedPdf]
	generation_states: list[GenerationState]
	total: int
	page: int
	page_size: int
	total_pages: int


class ListMyUploadedPdfsUseCase:
	"""List the requester's own uploaded PDFs, newest first, with the state of each generation."""

	def __init__(
		self,
		uploaded_pdf_repository: IUploadedPdfRepository,
		generation_job_repository: IGenerationJobRepository,
	):
		self._uploaded_pdf_repository = uploaded_pdf_repository
		self._generation_job_repository = generation_job_repository

	async def execute(self, owner_id: UserId, page: int, page_size: int) -> PaginatedUploadedPdfs:
		items = await self._uploaded_pdf_repository.find_all_by_owner(
			owner_id=owner_id, page=page, page_size=page_size
		)
		total = await self._uploaded_pdf_repository.count_all_by_owner(owner_id=owner_id)
		generation_states = await self._generation_job_repository.find_latest_states(
			[item.id for item in items]
		)
		return PaginatedUploadedPdfs(
			items=items,
			generation_states=generation_states,
			total=total,
			page=page,
			page_size=page_size,
			total_pages=(total + page_size - 1) // page_size,
		)
