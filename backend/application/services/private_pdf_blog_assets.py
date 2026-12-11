import re

from domain.entities.generation_job import GenerationJob
from domain.entities.uploaded_pdf import UploadedPdf
from domain.errors import UploadedPdfNotFoundError
from domain.repositories import (
	IGenerationJobRepository,
	IUploadedPdfRepository,
	IUploadedPdfStorageRepository,
)
from domain.value_objects import GenerationJobStatus, GenerationKind, LanguageCode, UserId


class PrivatePdfBlogAssets:
	"""Resolve stored figure references only for the committed attempt of an owned PDF."""

	FIGURE_REFERENCE = re.compile(r'https://private-figure\.invalid/([0-9]+)\.png\b')

	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		pdfs: IUploadedPdfRepository,
		jobs: IGenerationJobRepository,
	):
		self._storage = storage
		self._pdfs = pdfs
		self._jobs = jobs

	async def find_owned_result(
		self, paper_id: str, user_id: UserId | None
	) -> tuple[UploadedPdf, GenerationJob] | None:
		if not paper_id.startswith('pdf-'):
			return None
		pdf = await self._pdfs.find_by_public_id(paper_id)
		if pdf is None:
			return None
		if pdf.owner_id != user_id:
			raise UploadedPdfNotFoundError(paper_id)
		state = await self._jobs.find_latest_state(
			pdf.id, GenerationKind.BLOG, LanguageCode(LanguageCode.JAPANESE)
		)
		if state is None or state.job.status is not GenerationJobStatus.SUCCEEDED:
			raise UploadedPdfNotFoundError(paper_id)
		return pdf, state.job

	@staticmethod
	def revision(job: GenerationJob) -> str:
		return f'{job.id}/{job.attempt}'

	@classmethod
	def figure_key(cls, job: GenerationJob, position: int) -> str:
		return f'blog-figures/{cls.revision(job)}/{position}.png'

	async def sign_original(self, pdf: UploadedPdf) -> str:
		return await self._storage.create_signed_url(pdf.object_key, UploadedPdf.VIEW_URL_TTL)

	async def sign_figures(self, content: str, job: GenerationJob) -> str:
		references = {}
		for match in self.FIGURE_REFERENCE.finditer(content):
			reference = match.group()
			if reference not in references:
				references[reference] = await self._storage.create_signed_url(
					self.figure_key(job, int(match.group(1))), UploadedPdf.VIEW_URL_TTL
				)
		return self.FIGURE_REFERENCE.sub(lambda match: references[match.group()], content)
