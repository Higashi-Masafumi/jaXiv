from pydantic import BaseModel, ConfigDict

from domain.entities.uploaded_pdf import UploadedPdf
from domain.errors import UploadedPdfNotFoundError
from domain.repositories import (
	IGenerationJobRepository,
	IUploadedPdfRepository,
	IUploadedPdfStorageRepository,
)
from domain.services.blog_read_policy import BlogReadPolicy
from domain.value_objects.blog_reader import BlogReader
from domain.value_objects.blog_generation_attempt import BlogGenerationAttempt
from domain.value_objects import GenerationKind, LanguageCode


class PublishedPdfBlog(BaseModel):
	model_config = ConfigDict(frozen=True)

	pdf: UploadedPdf
	attempt: BlogGenerationAttempt


class PrivatePdfBlogAssets:
	"""Resolve stored figure references only for the committed attempt of an owned PDF."""

	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		pdfs: IUploadedPdfRepository,
		jobs: IGenerationJobRepository,
	):
		self._storage = storage
		self._pdfs = pdfs
		self._jobs = jobs

	async def find_published_blog_for_reader(
		self, paper_id: str, reader: BlogReader
	) -> PublishedPdfBlog | None:
		"""Return None for legacy articles whose assets have no generation attempt."""
		if not paper_id.startswith('pdf-'):
			return None
		pdf = await self._pdfs.find_by_public_id(paper_id)
		if pdf is None:
			return None
		if not BlogReadPolicy.is_owner(reader, pdf.owner_id):
			raise UploadedPdfNotFoundError(paper_id)
		state = await self._jobs.find_latest_state(
			pdf.id, GenerationKind.BLOG, LanguageCode(LanguageCode.JAPANESE)
		)
		attempt = state.job.published_blog_attempt if state else None
		if attempt is None:
			raise UploadedPdfNotFoundError(paper_id)
		return PublishedPdfBlog(pdf=pdf, attempt=attempt)

	async def sign_original(self, pdf: UploadedPdf) -> str:
		return await self._storage.create_signed_url(pdf.object_key, UploadedPdf.VIEW_URL_TTL)

	async def replace_figure_references_with_signed_urls(
		self, content: str, attempt: BlogGenerationAttempt
	) -> str:
		references: dict[str, str] = {}
		for match in attempt.FIGURE_REFERENCE.finditer(content):
			reference = match.group()
			if reference not in references:
				references[reference] = await self._storage.create_signed_url(
					attempt.figure_object_key(int(match.group(1))), UploadedPdf.VIEW_URL_TTL
				)
		return attempt.FIGURE_REFERENCE.sub(lambda match: references[match.group()], content)
